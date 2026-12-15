"""Retrieval over terms-of-service chunks with FastEmbed.

FastEmbed (ONNX, CPU) embeds the chunks locally; the default model is BAAI/bge-small-en-v1.5. The first use downloads
the model (~70 MB) into cache/fastembed. When FastEmbed or its model is not available (no network on first use),
a deterministic hashing embedder is used instead and every trace records which embedder answered - results of the
two are never mixed in one index.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from functools import lru_cache

import numpy as np

from agent.schemas import Chunk
from core.paths import paths
from core.textutil import fold
from tools.scripts.terms_rag.chunking import chunk_text

FASTEMBED_MODEL = "BAAI/bge-small-en-v1.5"
WORD = re.compile(r"[a-z0-9]+")
STOP = set("a an the and or of to in on for is are be by it you your this that with at as from can do does i my "
           "me we our not no if any".split())


class HashingEmbedder:
    """Offline fallback: bag of word stems hashed into 512 dimensions (no semantics beyond shared stems)."""

    name = "hashing-fallback"

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), 512), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in WORD.findall(fold(text)):
                if word in STOP:
                    continue
                stem = word[:5]
                bucket = int(hashlib.md5(stem.encode()).hexdigest(), 16) % 512
                out[row, bucket] += 1.0
        return _normalise(out)


class FastEmbedEmbedder:
    def __init__(self, model: str = FASTEMBED_MODEL):
        from fastembed import TextEmbedding

        self.name = f"fastembed:{model}"
        self._model = TextEmbedding(model_name=model, cache_dir=str(paths.cache_dir("fastembed")))

    def embed(self, texts: list[str]) -> np.ndarray:
        return _normalise(np.asarray(list(self._model.embed(texts)), dtype=np.float32))


def _normalise(vectors: np.ndarray) -> np.ndarray:
    return vectors / (np.linalg.norm(vectors, axis=1, keepdims=True) + 1e-9)


@lru_cache(maxsize=2)
def get_embedder(prefer: str | None = None):
    """FastEmbed when possible, otherwise the hashing fallback.

    prefer (or the SUBAGENT_EMBEDDER variable) = 'hashing' forces the fallback, e.g. for an offline evaluation run.
    """
    prefer = prefer or os.environ.get("SUBAGENT_EMBEDDER", "fastembed")
    if prefer == "fastembed":
        try:
            embedder = FastEmbedEmbedder()
            embedder.embed(["warm-up"])
            return embedder
        except Exception:  # noqa: BLE001 - missing package, no network for the model download, ONNX errors
            pass
    return HashingEmbedder()


class TermsIndex:
    """All terms chunks of a case in one matrix; search can be limited to one service."""

    def __init__(self, terms: dict[str, str], embedder=None, chunk_chars: int = 320, overlap: int = 0):
        self.embedder = embedder or get_embedder()
        self.chunks: list[Chunk] = []
        for service, text in terms.items():
            for number, piece in enumerate(chunk_text(text, chunk_chars, overlap)):
                self.chunks.append(Chunk(id=f"terms:{service}#{number}", service=service, text=piece))
        self.vectors = self.embedder.embed([c.text for c in self.chunks]) if self.chunks else np.zeros((0, 1))

    def search(self, query: str, service: str | None = None, k: int = 3) -> list[Chunk]:
        if not self.chunks:
            return []
        scores = self.vectors @ self.embedder.embed([query])[0]
        order = np.argsort(-scores)
        hits = []
        for index in order:
            chunk = self.chunks[int(index)]
            if service and fold(chunk.service) != fold(service):
                continue
            score = float(scores[int(index)])
            if math.isnan(score):
                continue
            hits.append(chunk.model_copy(update={"score": round(score, 4)}))
            if len(hits) == k:
                break
        return hits
