"""Indeks fragmentow regulaminu: embeddingi z Ollamy (cache/rag) albo, bez modelu, slowa kluczowe."""

from __future__ import annotations

import hashlib
import json

import numpy as np

from core.paths import paths
from core.textutil import fold
from llm.client import LLMError, get_client


class ChunkIndex:
    def __init__(self, chunks: list[str]):
        self.chunks = chunks
        self.vectors: np.ndarray | None = None
        self.method = "keywords"

    @classmethod
    def build(cls, doc_text: str, chunks: list[str]) -> ChunkIndex:
        index = cls(chunks)
        client = get_client()
        if client is None or not chunks:
            return index
        key = hashlib.sha256(f"{client.embed_model}|{doc_text}".encode()).hexdigest()[:24]
        file = paths.cache_dir("rag") / f"{key}.npz"
        try:
            if file.is_file():
                index.vectors = np.load(file)["vectors"]
            else:
                vectors = np.asarray(client.embed(chunks), dtype=np.float32)
                np.savez_compressed(file, vectors=vectors, chunks=np.asarray(json.dumps(chunks)))
                index.vectors = vectors
            index.vectors = index.vectors / (np.linalg.norm(index.vectors, axis=1, keepdims=True) + 1e-9)
            index.method = "embeddings"
        except (LLMError, ValueError, OSError):
            index.vectors = None
        return index

    def search(self, query: str, keywords: tuple[str, ...], k: int) -> list[int]:
        if self.vectors is not None:
            client = get_client()
            try:
                q = np.asarray(client.embed([query])[0], dtype=np.float32) if client else None
            except LLMError:
                q = None
            if q is not None:
                q = q / (np.linalg.norm(q) + 1e-9)
                scores = self.vectors @ q
                return [int(i) for i in np.argsort(-scores)[:k]]
        scored = []
        for i, chunk in enumerate(self.chunks):
            text = fold(chunk)
            score = sum(text.count(word) for word in keywords)
            if score:
                scored.append((score, i))
        return [i for _, i in sorted(scored, reverse=True)[:k]]
