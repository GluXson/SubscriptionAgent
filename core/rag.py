"""Retrieval (RAG) shared by the pipeline and the agent.

Used in two places:
1. while the pipeline model classifies unknown domains from the browser history - every domain gets the most
   similar known services from the catalog as reference (detect_subscriptions -> classify_domains),
2. before the agent loop starts - one index over everything known about the session: the user's subscriptions,
   their catalog entries (plans, categories) and their terms of service (agent/session.py).

Embeddings: the Ollama embedding model (bge-m3) when the app's model runtime is up, otherwise FastEmbed
(bge-small-en-v1.5) and, without it, the deterministic hashing embedder. The index remembers which embedder built it,
so a query is always embedded by the same one (also in the MCP server process).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from pydantic import BaseModel

from core.textutil import fold


class Doc(BaseModel):
    id: str
    kind: str  # subscription | catalog | terms | web
    service: str = ""
    text: str
    source: str = ""
    score: float = 0.0


def _normalise(vectors: np.ndarray) -> np.ndarray:
    return vectors / (np.linalg.norm(vectors, axis=1, keepdims=True) + 1e-9)


@dataclass
class OllamaEmbedder:
    client: object
    model: str

    @property
    def name(self) -> str:
        return f"ollama:{self.model}"

    def embed(self, texts: list[str]) -> np.ndarray:
        return _normalise(np.asarray(self.client.embed(texts, model=self.model), dtype=np.float32))


def embedder_for(name: str | None = None):
    """The embedder named `name` (as stored in an index) or the best one available now."""
    from llm.client import get_client

    client = get_client()
    if name is None or name.startswith("ollama:"):
        model = name.split(":", 1)[1] if name else getattr(client, "embed_model", "")
        if client is not None and model:
            return OllamaEmbedder(client, model)
        if name:
            raise RuntimeError(f"The index was built with {name}, which is unavailable now.")
    from agent.retrieval import get_embedder

    if name and name.startswith("hashing"):
        return get_embedder("hashing")
    return get_embedder()


class Index:
    def __init__(self, docs: list[Doc], embedder=None, vectors: np.ndarray | None = None):
        self.docs = docs
        self.embedder = embedder or embedder_for()
        if vectors is None:
            vectors = self.embedder.embed([d.text for d in docs]) if docs else np.zeros((0, 1), dtype=np.float32)
        self.vectors = vectors

    @property
    def embedder_name(self) -> str:
        return self.embedder.name

    def search(self, query: str, k: int = 3, service: str | None = None, kinds: tuple[str, ...] | None = None,
               min_score: float = -1.0) -> list[Doc]:
        if not self.docs:
            return []
        scores = self.vectors @ self.embedder.embed([query])[0]
        hits = []
        for i in np.argsort(-scores):
            doc = self.docs[int(i)]
            if service and fold(doc.service) != fold(service):
                continue
            if kinds and doc.kind not in kinds:
                continue
            score = float(scores[int(i)])
            if np.isnan(score) or score < min_score:
                continue
            hits.append(doc.model_copy(update={"score": round(score, 4)}))
            if len(hits) == k:
                break
        return hits

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        np.save(folder / "vectors.npy", self.vectors)
        (folder / "docs.json").write_text(json.dumps({"embedder": self.embedder_name,
                                                      "docs": [d.model_dump() for d in self.docs]},
                                                     ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, folder: Path) -> Index:
        raw = json.loads((folder / "docs.json").read_text(encoding="utf-8"))
        return cls([Doc.model_validate(d) for d in raw["docs"]], embedder_for(raw["embedder"]),
                   np.load(folder / "vectors.npy"))


def catalog_text(service) -> str:
    plans = "; ".join(f"{p.name} {p.price} {p.currency} {p.period}" for p in service.plans if p.price is not None)
    return (f"{service.name}. Categories: {', '.join(service.categories) or 'unknown'}. "
            f"Websites: {', '.join(service.domains)}. "
            f"{'Always a paid subscription.' if service.requires_subscription else 'Also usable for free.'}"
            + (f" Plans: {plans}." if plans else ""))


@lru_cache(maxsize=2)
def _catalog_index(embedder_name: str) -> Index:
    from core.catalog import load_catalog

    docs = [Doc(id=f"catalog:{s.id}", kind="catalog", service=s.name, text=catalog_text(s), source="catalog")
            for s in load_catalog()]
    return Index(docs, embedder_for(embedder_name))


def similar_services(query: str, k: int = 2) -> list[str]:
    """RAG over the catalog for one unknown domain: the k most similar known services, as short references.
    Empty when no embedder from the model runtime is available (the classification then runs without them)."""
    from llm.client import get_client

    client = get_client()
    if client is None or not getattr(client, "embed_model", ""):
        return []
    try:
        index = _catalog_index(f"ollama:{client.embed_model}")
        return [f"{d.service} ({d.text.split('Categories: ')[1].split('.')[0]}; score {d.score:.2f})"
                for d in index.search(query, k=k)]
    except Exception:  # noqa: BLE001 - no embedding model: classification without references
        return []
