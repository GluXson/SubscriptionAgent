"""Starting the model: own Ollama in runtime/ (Windows, Linux) or an existing server.

`prepare()` runs BEFORE the application window: it checks Ollama (missing -> downloads it), starts it
and downloads the models (main, vision, embeddings). If anything fails, the application
keeps working in no-model mode (tools use rules instead of the LLM).
"""

from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
import tarfile
import threading
import time
import zipfile
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable

import requests

from core.paths import paths
from core.settings import LLMSettings, get_settings
from core.tracing import log_event
from llm.client import LLMError, OllamaClient, set_client

RELEASES = os.environ.get("SUBAGENT_OLLAMA_RELEASES", "https://github.com/ollama/ollama/releases/latest/download/")


class State(str, Enum):
    IDLE = "idle"
    STARTING = "starting"
    DOWNLOADING = "downloading"
    PULLING = "pulling"
    READY = "ready"
    FAILED = "failed"
    OFF = "off"


DOWNLOAD_SHARE = 0.85


@dataclass
class Step:
    """One preparation step - shown in a list in the application window."""

    key: str
    label: str
    status: str = "pending"
    progress: float | None = None
    detail: str = ""


MODEL_KEYS = ("model", "agent_model", "vision_model", "embed_model")


def _arch() -> str:
    machine = platform.machine().lower()
    return "arm64" if machine in {"arm64", "aarch64"} else "amd64"


def _asset_name() -> str:
    system = platform.system()
    if system == "Windows":
        return f"ollama-windows-{_arch()}.zip"
    if system == "Linux":
        return f"ollama-linux-{_arch()}.tar.zst"
    raise LLMError("Automatic Ollama download works on Windows and Linux. "
                   "On macOS install Ollama manually or set llm.mode = \"external\".")


def _safe_target(base: Path, name: str) -> Path:
    target = (base / name).resolve()
    if not target.is_relative_to(base.resolve()):
        raise LLMError(f"The archive contains a forbidden path: {name}")
    return target


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class LocalRuntime:
    def __init__(self, settings: LLMSettings | None = None, with_selfcheck: bool = False):
        self.settings = settings or get_settings().llm
        self.fatal = ""
        self.state = State.IDLE
        self.message = ""
        self.progress: float | None = None
        self.base_url = ""
        self._process: subprocess.Popen | None = None
        self.warnings: list[str] = []
        self._done = threading.Event()
        self.steps = self._plan()
        if with_selfcheck:
            self.steps.insert(0, Step("selfcheck", "Tool test"))

    def _plan(self) -> list[Step]:
        mode = self.settings.mode
        if mode == "off":
            return [Step("off", "Language model", "skipped", detail="disabled in settings")]
        steps = [Step("engine", "Connection to the Ollama server" if mode == "external" else "Ollama engine")]
        if mode == "local":
            steps.append(Step("server", "Starting the model server"))
        for key in MODEL_KEYS:
            if getattr(self.settings, key):
                steps.append(Step(key, self._label(key)))
        return steps

    def _label(self, key: str) -> str:
        label = {"model": "Fast pipeline model", "agent_model": "Agent model",
                 "vision_model": "Model for invoices and photos", "embed_model": "Model for terms of service"}[key]
        name = getattr(self.settings, key)
        return f"{label} ({'matched to hardware' if name == 'auto' else name})"

    def _resolve_models(self) -> None:
        """Concrete models instead of "auto" (hardware detection takes a moment - hence the background thread)."""
        from llm.models import resolve

        self.settings = resolve(self.settings)
        for step in self.steps:
            if step.key in MODEL_KEYS:
                step.label = self._label(step.key)

    def step(self, key: str) -> Step:
        return next(s for s in self.steps if s.key == key)

    def _step_set(self, key: str, status: str, detail: str = "", progress: float | None = None) -> None:
        """Progress of the active step never goes down (later phases - unpacking, verification - do not move it back)."""
        step = self.step(key)
        if status == "active" and step.status == "active" and step.progress is not None:
            progress = step.progress if progress is None else max(step.progress, progress)
        step.status, step.detail, step.progress = status, detail, progress
        self.message = f"{step.label}: {detail}" if detail else step.label
        self.progress = progress

    @property
    def done(self) -> bool:
        return self._done.is_set()

    @property
    def overall(self) -> float:
        total = 0.0
        for step in self.steps:
            if step.status in ("done", "failed", "skipped"):
                total += 1
            elif step.status == "active":
                total += step.progress or 0.0
        return total / len(self.steps) if self.steps else 1.0

    @property
    def ollama_dir(self) -> Path:
        return paths.runtime / "ollama"

    @property
    def models_dir(self) -> Path:
        return paths.runtime / "models"

    def _set(self, state: State, message: str | None = None, progress: float | None = None) -> None:
        self.state = state
        if message is not None:
            self.message, self.progress = message, progress

    def prepare(self) -> bool:
        """Blocking: Ollama (check -> download -> start) and all models. Progress in self.steps.

        The main model is required (without it: rules mode). A missing vision or embedding model
        only disables those features.
        """
        current = "engine"
        try:
            mode = self.settings.mode
            if mode == "off":
                self._set(State.OFF, "Model disabled in settings.")
                return False

            self._set(State.STARTING, "Checking the Ollama engine…")
            self._step_set("engine", "active", "checking…")
            if mode == "external":
                self.base_url = self.settings.base_url.rstrip("/") or "http://127.0.0.1:11434"
                self._wait_for_server(timeout=15)
                self._step_set("engine", "done", self.base_url)
            else:
                binary = self._find_or_download()
                self._step_set("engine", "done", "ready")
                current = "server"
                self._step_set("server", "active", "starting…")
                self._serve(binary)
                self._step_set("server", "done", "running")

            self._resolve_models()
            client = OllamaClient(self.base_url, self.settings)
            for key in MODEL_KEYS:
                name = getattr(self.settings, key)
                same = {"vision_model": ("model", "agent_model"), "agent_model": ("model",)}.get(key, ())
                twin = next((k for k in same if getattr(self.settings, k) == name), None)
                if not name or twin:
                    if name:
                        self._step_set(key, "done", f"same model as the {'agent' if twin == 'agent_model' else 'pipeline'} one")
                    continue
                current = key
                self._set(State.PULLING)
                self._step_set(key, "active", "checking…")
                try:
                    downloaded = client.ensure_model(
                        name, on_progress=lambda text, fraction, k=key: self._step_set(k, "active", text, fraction),
                        models_dir=self.models_dir if mode == "local" else None)
                    self._step_set(key, "done", "downloaded" if downloaded else "already downloaded")
                except LLMError as error:
                    if key == "model":
                        raise
                    setattr(client, key, "")
                    self._step_set(key, "failed", "unavailable - feature disabled")
                    self.warnings.append(f"Model {name} unavailable ({error}) - this feature is disabled.")
                    log_event("runtime_model_failed", model=name, error=str(error))

            set_client(client)
            threading.Thread(target=client.warm_up, name="warm-up", daemon=True).start()
            self._set(State.READY, f"Model {self.settings.model} ready.")
            log_event("runtime_ready", base_url=self.base_url, warnings=self.warnings)
            return True
        except Exception as error:
            self._set(State.FAILED, f"Model unavailable: {error}")
            self._step_set(current, "failed", str(error)[:160])
            for step in self.steps:
                if step.status == "pending":
                    step.status, step.detail = "skipped", "skipped"
            log_event("runtime_failed", error=str(error))
            self.stop()
            return False
        finally:
            self._done.set()

    def log_progress(self, interval: float = 1.0) -> None:
        """Progress to logs/app.log (background thread) - useful for diagnostics."""
        def loop() -> None:
            last = ""
            while not self.done:
                line = f"[{self.overall:.0%}] {self.message}"
                if line != last:
                    print(line, flush=True)
                    last = line
                time.sleep(interval)
            print(f"[100%] {self.message}", flush=True)
        threading.Thread(target=loop, name="runtime-log", daemon=True).start()

    def start_background(self, before: Callable[[LocalRuntime], bool] | None = None) -> None:
        """Background thread: first `before` (e.g. selfcheck), then prepare(). The window starts immediately."""
        def work() -> None:
            if before is not None and not before(self):
                for step in self.steps:
                    if step.status == "pending":
                        step.status, step.detail = "skipped", "skipped"
                self.state = State.FAILED
                self._done.set()
                return
            self.prepare()
        threading.Thread(target=work, name="runtime-prepare", daemon=True).start()
        self.log_progress()

    def set_step(self, key: str, status: str, detail: str = "", progress: float | None = None) -> None:
        self._step_set(key, status, detail, progress)

    def wait(self, timeout: float | None = None) -> bool:
        self._done.wait(timeout)
        return self.state == State.READY

    def stop(self) -> None:
        set_client(None)
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()

    def _binary_name(self) -> str:
        return "ollama.exe" if platform.system() == "Windows" else "ollama"

    def _find_or_download(self) -> Path:
        name = self._binary_name()
        for candidate in (self.ollama_dir / name, self.ollama_dir / "bin" / name):
            if candidate.is_file():
                return candidate
        system_binary = shutil.which("ollama")
        if system_binary:
            return Path(system_binary)
        self._download()
        for candidate in (self.ollama_dir / name, self.ollama_dir / "bin" / name):
            if candidate.is_file():
                if platform.system() != "Windows":
                    candidate.chmod(0o755)
                return candidate
        raise LLMError("The ollama binary was not found after unpacking.")

    def _download(self) -> None:
        asset = _asset_name()
        self.ollama_dir.mkdir(parents=True, exist_ok=True)
        archive = paths.cache_dir("downloads") / asset
        self._set(State.DOWNLOADING, "Downloading the Ollama engine…", 0.0)
        self._step_set("engine", "active", "downloading…", 0.0)

        from core.download import download, human

        download(RELEASES + asset, archive,
                 on_progress=lambda done, total, speed: self._step_set(
                     "engine", "active", human(done, total, speed), DOWNLOAD_SHARE * done / total if total else None))

        def unpacked(fraction: float) -> None:
            self._step_set("engine", "active", f"rozpakowywanie… {fraction:.0%}",
                           DOWNLOAD_SHARE + (1 - DOWNLOAD_SHARE) * min(fraction, 1.0))

        unpacked(0.0)
        try:
            if asset.endswith(".zip"):
                with zipfile.ZipFile(archive) as package:
                    members = package.infolist()
                    for member in members:
                        _safe_target(self.ollama_dir, member.filename)
                    total = sum(m.file_size for m in members) or 1
                    done = 0
                    for member in members:
                        package.extract(member, self.ollama_dir)
                        done += member.file_size
                        unpacked(done / total)
            else:
                import zstandard

                size = archive.stat().st_size or 1
                with archive.open("rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as reader:
                    with tarfile.open(fileobj=reader, mode="r|") as package:
                        for member in package:
                            _safe_target(self.ollama_dir, member.name)
                            package.extract(member, self.ollama_dir, filter="data")
                            unpacked(raw.tell() / size)
            unpacked(1.0)
        finally:
            archive.unlink(missing_ok=True)

    def _serve(self, binary: Path) -> None:
        self._set(State.STARTING, "Starting the local model server…")
        self.models_dir.mkdir(parents=True, exist_ok=True)
        port = _free_port()
        self.base_url = f"http://127.0.0.1:{port}"

        env = os.environ.copy()
        env.update({
            "OLLAMA_HOST": f"127.0.0.1:{port}",
            "OLLAMA_MODELS": str(self.models_dir),
            "OLLAMA_NO_CLOUD": "1",
            "OLLAMA_KEEP_ALIVE": "30m",
        })
        log = (paths.logs / "ollama.log").open("ab")
        self._process = subprocess.Popen(
            [str(binary), "serve"],
            cwd=paths.runtime,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._wait_for_server(timeout=120)

    def _wait_for_server(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._process is not None and self._process.poll() is not None:
                raise LLMError("The Ollama server stopped (details: logs/ollama.log).")
            try:
                requests.get(f"{self.base_url}/api/tags", timeout=2).raise_for_status()
                return
            except requests.RequestException:
                time.sleep(0.5)
        raise LLMError(f"The model server does not respond at {self.base_url}.")
