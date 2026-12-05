"""Szybkie pobieranie modeli: pliki modelu (warstwy) prosto z rejestru Ollamy, wieloma polaczeniami.

Ollama pobiera model jednym strumieniem na warstwe, co czesto nie wykorzystuje lacza. Tu:
1. pobieramy manifest modelu z rejestru (registry.ollama.ai),
2. kazda warstwe pobiera core/download.py (kilkanascie polaczen naraz, sha256, wznawianie)
   prosto do runtime/models/blobs/sha256-<skrot> - tam, gdzie trzyma je Ollama,
3. potem zwykle `ollama pull` widzi gotowe warstwy (nie pobiera ich ponownie) i tylko zapisuje manifest.
Gdy cokolwiek sie nie uda, zostaje zwykle pobieranie przez Ollame.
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
    """'llama3.2:3b' -> ('library', 'llama3.2', '3b'); 'uzytkownik/model' -> ('uzytkownik', 'model', 'latest')."""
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
    """Pobiera brakujace warstwy modelu do models_dir/blobs. Zwraca liczbe pobranych bajtow."""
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
