"""Ollama client: chat with a JSON schema, embeddings, model download, response cache."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any, Callable, Protocol

import requests

from core.paths import paths
from core.settings import LLMSettings, get_settings
from core.tracing import log_event


class LLMError(RuntimeError):
    pass


class LLMClient(Protocol):
    model: str
    agent_model: str
    embed_model: str
    vision_model: str

    def chat(self, messages: list[dict], *, schema: dict | None = None, images: list[str] | None = None,
             model: str | None = None, task: str = "", max_tokens: int | None = None) -> str: ...

    def embed(self, texts: list[str], *, model: str | None = None) -> list[list[float]]: ...


KEEP_ALIVE = "30m"

PULL_STATUS = {
    "pulling": "downloading…", "verifying": "verifying…", "writing": "writing…",
    "success": "done", "removing": "cleaning up…",
}


def _full_name(name: str) -> str:
    return name if ":" in name else f"{name}:latest"


class OllamaClient:
    def __init__(self, base_url: str, settings: LLMSettings | None = None):
        self.base_url = base_url.rstrip("/")
        self.settings = settings or get_settings().llm
        self.model = self.settings.model
        self.agent_model = self.settings.agent_model if self.settings.agent_model != "auto" else self.settings.model
        self.embed_model = self.settings.embed_model
        self.vision_model = self.settings.vision_model
        self._known: set[str] = set()
        self._no_think: set[str] = set()
        self._pull_lock = threading.Lock()
        self.usage_log: list[dict] = []  # one entry per chat call: tokens and time (local Ollama: 0 USD)

    def _post(self, path: str, body: dict, timeout: float | None = None) -> dict:
        try:
            response = requests.post(
                f"{self.base_url}{path}", json=body,
                timeout=(10, timeout or self.settings.timeout_s),
            )
            if response.status_code >= 400:
                try:
                    detail = response.json().get("error") or response.text
                except ValueError:
                    detail = response.text
                raise LLMError(f"Ollama {response.status_code}: {detail[:300]}")
            payload = response.json()
        except (requests.RequestException, ValueError) as error:
            raise LLMError(f"Connection error with Ollama: {error}") from error
        if isinstance(payload, dict) and payload.get("error"):
            raise LLMError(str(payload["error"]))
        return payload

    def installed_models(self) -> set[str]:
        try:
            response = requests.get(f"{self.base_url}/api/tags", timeout=10)
            response.raise_for_status()
            return {_full_name(m["name"]) for m in response.json().get("models", [])}
        except (requests.RequestException, ValueError, KeyError) as error:
            raise LLMError(f"Cannot get the model list: {error}") from error

    def ensure_model(self, name: str, on_progress: Callable[[str, float | None], None] | None = None,
                     models_dir: Path | None = None) -> bool:
        """Returns True if the model had to be downloaded.

        models_dir (own Ollama in runtime/): we first download the model layers ourselves, with many connections
        (llm/registry.py) - full link speed. Then Ollama's `pull` only recognises them and writes the manifest.
        """
        full = _full_name(name)
        if full in self._known:
            return False
        with self._pull_lock:
            if full in self.installed_models():
                self._known.add(full)
                return False
            if models_dir is not None:
                self._prefetch(name, models_dir, on_progress)
            self.pull(name, on_progress)
            self._known.add(full)
            return True

    def _prefetch(self, name: str, models_dir: Path, on_progress) -> None:
        from core.download import DownloadError, human
        from llm import registry

        def report(done: int, total: int, speed: float) -> None:
            if on_progress and total:
                on_progress(human(done, total, speed), 0.9 * done / total)

        try:
            fetched = registry.prefetch(name, models_dir, report)
            log_event("model_prefetch", model=name, bytes=fetched)
        except (requests.RequestException, DownloadError, OSError, ValueError, KeyError) as error:
            log_event("model_prefetch_failed", model=name, error=str(error))

    def pull(self, name: str, on_progress: Callable[[str, float | None], None] | None = None) -> None:
        """Downloads a model; progress is counted across all layers (bytes downloaded / bytes total)."""
        layers: dict[str, tuple[int, int]] = {}
        try:
            with requests.post(
                f"{self.base_url}/api/pull", json={"model": name, "stream": True},
                stream=True, timeout=(10, 7200),
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line:
                        continue
                    item = json.loads(line)
                    if item.get("error"):
                        raise LLMError(item["error"])
                    if not on_progress:
                        continue
                    digest, total = item.get("digest"), item.get("total")
                    if digest and total:
                        layers[digest] = (item.get("completed") or 0, total)
                    done = sum(c for c, _ in layers.values())
                    size = sum(t for _, t in layers.values())
                    status = item.get("status", "")
                    if status.startswith("pulling") and size:
                        on_progress(f"{done / 1e9:.2f} / {size / 1e9:.2f} GB", 0.9 * done / size)
                    else:
                        on_progress(PULL_STATUS.get(status.split(" ")[0], status), None)
        except (requests.RequestException, ValueError) as error:
            raise LLMError(f"Could not download model {name}: {error}") from error

    def chat(self, messages: list[dict], *, schema: dict | None = None, images: list[str] | None = None,
             model: str | None = None, task: str = "", max_tokens: int | None = None) -> str:
        model = model or self.model
        messages = [dict(m) for m in messages]
        if images:
            messages[-1]["images"] = images

        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": self.settings.temperature, "num_ctx": self.settings.num_ctx,
                        "top_k": 20, "top_p": 0.8, "repeat_penalty": 1.05},
            "keep_alive": KEEP_ALIVE,
        }
        if self.settings.think is not None and model not in self._no_think:
            body["think"] = self.settings.think
        if max_tokens:
            body["options"]["num_predict"] = max_tokens
        if schema is not None:
            body["format"] = schema

        cache_file = None
        if self.settings.cache_responses:
            key = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]
            cache_file = paths.cache_dir("llm") / f"{key}.json"
            if cache_file.is_file():
                log_event("llm_call", task=task, model=model, cached=True)
                self.usage_log.append({"model": model, "task": task, "input_tokens": 0, "output_tokens": 0,
                                       "model_ms": 0.0, "cached": True})
                return json.loads(cache_file.read_text(encoding="utf-8"))["content"]

        self.ensure_model(model)
        started = time.perf_counter()
        try:
            payload = self._post("/api/chat", body)
        except LLMError as error:
            if "think" not in body or "think" not in str(error).lower():
                raise
            self._no_think.add(model)
            body.pop("think")
            payload = self._post("/api/chat", body)
        content = (payload.get("message") or {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise LLMError("The model returned an empty response.")
        if payload.get("done_reason") == "length":
            raise LLMError("Answer cut off by the length limit.")

        self.usage_log.append({"model": model, "task": task, "input_tokens": payload.get("prompt_eval_count", 0),
                               "output_tokens": payload.get("eval_count", 0),
                               "model_ms": round((time.perf_counter() - started) * 1000, 1)})
        log_event(
            "llm_call", task=task, model=model, cached=False,
            input_tokens=payload.get("prompt_eval_count", 0),
            output_tokens=payload.get("eval_count", 0),
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            response=content,
        )
        if cache_file is not None:
            cache_file.write_text(json.dumps({"content": content}, ensure_ascii=False), encoding="utf-8")
        return content

    def warm_up(self, model: str | None = None) -> None:
        """Loads the model into memory in advance (the first real question does not wait for loading)."""
        try:
            self._post("/api/generate", {"model": model or self.model, "keep_alive": KEEP_ALIVE}, timeout=300)
        except LLMError:
            pass

    def embed(self, texts: list[str], *, model: str | None = None) -> list[list[float]]:
        model = model or self.embed_model
        if not model:
            raise LLMError("The embedding model is disabled.")
        self.ensure_model(model)
        payload = self._post("/api/embed", {"model": model, "input": texts})
        vectors = payload.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise LLMError("Invalid /api/embed response.")
        return vectors


_client: LLMClient | None = None


def set_client(client: LLMClient | None) -> None:
    global _client
    _client = client


def get_client() -> LLMClient | None:
    return _client


def fingerprint() -> str:
    """Identifies the current model (used in the cache key of tools with USES_LLM)."""
    client = _client
    if client is None:
        return "llm-off"
    return (f"{type(client).__name__}|{client.model}|{getattr(client, 'agent_model', '')}|{client.embed_model}"
            f"|{client.vision_model}")
