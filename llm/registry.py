"""Fast model download: model files (layers) straight from the Ollama registry, with many connections.

Ollama downloads a model with one stream per layer, which often does not use the whole link. Here:
1. we fetch the model manifest from the registry (registry.ollama.ai),
2. each layer is downloaded by core/download.py (a dozen connections at once, sha256, resuming)
   straight to runtime/models/blobs/sha256-<digest> - where Ollama keeps them,
3. then a plain `ollama pull` sees the ready layers (does not download them again) and only writes the manifest.
If anything fails, the plain download through Ollama remains.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import requests

from core.download import download

REGISTRY = os.environ.get("SUBAGENT_OLLAMA_REGISTRY", "https://registry.ollama.ai").rstrip("/")
MANIFEST_TYPES = ("application/vnd.docker.distribution.manifest.v2+json, "
                  "application/vnd.oci.image.manifest.v1+json")


def split_name(name: str) -> tuple[str, str, str]:
    """'llama3.2:3b' -> ('library', 'llama3.2', '3b'); 'user/model' -> ('user', 'model', 'latest')."""
    model, _, tag = name.partition(":")
    namespace, _, repo = model.rpartition("/")
    return namespace or "library", repo, tag or "latest"


def manifest(name: str) -> dict:
    namespace, repo, tag = split_name(name)
    response = requests.get(f"{REGISTRY}/v2/{namespace}/{repo}/manifests/{tag}",
                            headers={"Accept": MANIFEST_TYPES}, timeout=(15, 60))
    response.raise_for_status()
    return response.json()


def blob_path(models_dir: Path, digest: str) -> Path:
    return models_dir / "blobs" / digest.replace(":", "-")


def prefetch(name: str, models_dir: Path,
             on_progress: Callable[[int, int, float], None] | None = None) -> int:
    """Downloads the missing model layers to models_dir/blobs. Returns the number of bytes downloaded."""
    namespace, repo, _ = split_name(name)
    data = manifest(name)
    layers = [*data.get("layers", []), data["config"]] if data.get("config") else list(data.get("layers", []))
    missing = []
    for layer in layers:
        target = blob_path(models_dir, layer["digest"])
        if not (target.is_file() and target.stat().st_size == layer["size"]):
            missing.append(layer)
    total = sum(layer["size"] for layer in missing)
    finished = 0
    for layer in sorted(missing, key=lambda item: -item["size"]):
        digest = layer["digest"]

        def report(done: int, _total: int, speed: float, base: int = finished) -> None:
            if on_progress:
                on_progress(base + done, total, speed)

        download(f"{REGISTRY}/v2/{namespace}/{repo}/blobs/{digest}", blob_path(models_dir, digest),
                 size=layer["size"], sha256=digest.split(":", 1)[1], on_progress=report)
        finished += layer["size"]
    return total
