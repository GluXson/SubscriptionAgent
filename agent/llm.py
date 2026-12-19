"""Access to the local model (Ollama + Qwen) for the agent, with JSON-schema constrained output.

Inside the app the runtime has already created the client (llm.client.get_client()). From the CLI or the evaluation,
connect() reaches an Ollama server (SUBAGENT_LLM_BASE_URL, settings, or 127.0.0.1:11434); when none is running it
starts the app's own Ollama from runtime/. When no model is available, connect() returns None and callers use their
deterministic fallback; the backend name in every trace says which one ran.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ValidationError

from llm.client import LLMError, OllamaClient, get_client

PROMPTS = Path(__file__).parent / "prompts"


@lru_cache(maxsize=None)
def prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8").strip()


@lru_cache(maxsize=4)
def connect(base_url: str | None = None, model: str | None = None) -> OllamaClient | None:
    client = get_client()
    if client is not None and not base_url:
        return client  # type: ignore[return-value]
    from core.settings import get_settings

    settings = get_settings().llm
    url = base_url or os.environ.get("SUBAGENT_LLM_BASE_URL") or settings.base_url or "http://127.0.0.1:11434"
    try:
        client = OllamaClient(url, settings)
        installed = client.installed_models()
    except LLMError:
        return start_local_runtime(model) if not base_url else None
    wanted = model or (settings.model if settings.model != "auto" else "")
    if wanted:
        if not any(m.startswith(wanted) for m in installed):
            return None
        client.model = wanted
    else:
        qwen = sorted(m for m in installed if m.startswith("qwen"))
        if not qwen:
            return None
        client.model = qwen[-1]
    client.agent_model = client.model
    client.vision_model = client.model if settings.vision_model in ("auto", "") else settings.vision_model
    return client


_runtime = None

OFFLINE_USAGE = {"provider": "none (offline rules)", "calls": 0, "input_tokens": 0, "output_tokens": 0,
                 "model_ms": 0.0, "cost_usd": 0.0}


def usage_mark(client) -> int:
    return len(getattr(client, "usage_log", []) or [])


def usage_since(client, mark: int) -> dict:
    """Tokens and model time of the chat calls since `mark` (local Ollama: 0 USD)."""
    if client is None:
        return dict(OFFLINE_USAGE)
    calls = (getattr(client, "usage_log", []) or [])[mark:]
    kind = "ollama (local)" if isinstance(client, OllamaClient) else f"scripted ({type(client).__name__})"
    return {"provider": f"{kind} {calls[-1]['model'] if calls else getattr(client, 'model', '')}".strip(),
            "calls": len(calls), "input_tokens": sum(c["input_tokens"] for c in calls),
            "output_tokens": sum(c["output_tokens"] for c in calls),
            "model_ms": round(sum(c["model_ms"] for c in calls), 1), "cost_usd": 0.0}


def start_local_runtime(model: str | None = None) -> OllamaClient | None:
    """No Ollama running: start the desktop app's own Ollama from runtime/, the same way
    SubscriptionAgent.exe does (it downloads Ollama and the model only if they are missing).
    The server is stopped when this Python process exits."""
    global _runtime
    import atexit

    from core.settings import get_settings
    from llm.runtime import LocalRuntime

    settings = get_settings().llm
    if settings.mode == "off":
        return None
    update = {"embed_model": ""}
    if model:
        update |= {"model": model, "vision_model": model}
    runtime = LocalRuntime(settings.model_copy(update=update))
    print("Starting the local model (Ollama from runtime/)...", flush=True)
    if not runtime.prepare():
        print(f"Local model unavailable: {runtime.message} - using the offline policy.", flush=True)
        return None
    _runtime = runtime
    atexit.register(runtime.stop)
    print(f"Local model ready: {runtime.settings.model}", flush=True)
    return get_client()  # type: ignore[return-value]


def backend_name(client) -> str:
    return f"ollama:{client.model}" if client is not None else "offline-rules"


def chat_json(client, system: str, payload: dict | str, schema: type[BaseModel], *, task: str,
              images: list[str] | None = None, model: str | None = None, attempts: int = 2,
              max_tokens: int = 600) -> tuple[BaseModel, list[str], list[str]]:
    """Asks for JSON matching `schema`; on a schema error feeds the error back and retries.

    Returns (parsed, raw_answers, errors). Raises LLMError when nothing valid came back.
    """
    content = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=1, default=str)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]
    raws, errors = [], []
    for _ in range(attempts):
        raw = client.chat(messages, schema=schema.model_json_schema(), images=images, model=model, task=task,
                          max_tokens=max_tokens)
        raws.append(raw)
        try:
            return schema.model_validate_json(raw), raws, errors
        except (ValidationError, ValueError) as error:
            message = str(error).splitlines()[0][:300]
            errors.append(message)
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": json.dumps({"schema_error": message,
                                                                 "instruction": "Return JSON that matches the schema."})}]
    raise LLMError(f"{task}: no valid JSON after {attempts} attempts: {errors[-1] if errors else ''}")
