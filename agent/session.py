"""Session data handed from the pipeline to the agent: the confirmed subscriptions, the goal, the hard constraints
and the RAG index over everything known about them.

The folder (cache/sessions/<id>/) is the contract between the app and the MCP server process
(mcp_server/session_server.py): session.json + rag/ (docs.json, vectors.npy) + web/ (cached web_search results).

prepare() runs in the background right after the summary - while the user reads the goal suggestions - and must be
finished before the agent loop starts (RAG before the loop).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, Field

from core.catalog import find_by_id, find_by_name
from core.models import Subscription
from core.rag import Doc, Index, catalog_text


class Constraints(BaseModel):
    """Hard rules from the goal (parse_preferences) and the list ("Keep subscription"). Python enforces them."""

    keep: list[str] = Field(default_factory=list)
    avoid_penalties: bool = True


class SessionData(BaseModel):
    subscriptions: list[Subscription]
    goal: str = ""
    constraints: Constraints = Field(default_factory=Constraints)
    terms_found: list[str] = Field(default_factory=list)
    terms_missing: list[str] = Field(default_factory=list)
    embedder: str = ""
    demo: bool = False

    @classmethod
    def load(cls, folder: Path) -> SessionData:
        return cls.model_validate_json((folder / "session.json").read_text(encoding="utf-8"))

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "session.json").write_text(self.model_dump_json(indent=1), encoding="utf-8")


def service_of(sub: Subscription):
    return find_by_id(sub.service_id) or find_by_name(sub.name)


def subscription_text(sub: Subscription) -> str:
    usage = sub.usage
    parts = [f"{sub.name}: {sub.monthly_price if sub.monthly_price is not None else 'unknown'} "
             f"{sub.currency} per month", f"plan {sub.plan or 'unknown'}", f"contract {sub.contract}"]
    if usage and usage.active_days_90 is not None:
        parts.append(f"used on {usage.active_days_90} days in the last 90")
    if usage and usage.days_since_last_use is not None:
        parts.append(f"last used {usage.days_since_last_use} days ago")
    if sub.keep:
        parts.append("the user marked it 'Keep subscription'")
    return "; ".join(parts) + "."


def terms_document(sub: Subscription, fetch_online: bool):
    from tools.scripts.terms_rag.sources import from_catalog_url, from_user_folder

    doc = from_user_folder(sub.name)
    if doc is None and fetch_online:
        try:
            doc = from_catalog_url(sub.name, sub.service_id)
        except Exception:  # noqa: BLE001 - offline or blocked: no terms for this service
            doc = None
    return doc


def prepare(subscriptions: list[Subscription], folder: Path, *, demo: bool = False,
            fetch_online: bool | None = None, progress: Callable[[str], None] | None = None,
            terms: dict[str, str] | None = None) -> SessionData:
    """Builds the session folder and the RAG index (subscriptions + catalog entries + terms of service).
    terms: fixed terms texts by subscription name (the evaluation uses it instead of files or the web)."""
    from core.settings import get_settings
    from tools.scripts.terms_rag.chunking import chunk_text

    settings = get_settings().terms
    fetch = settings.fetch_online if fetch_online is None else fetch_online
    data = SessionData(subscriptions=subscriptions, demo=demo,
                       constraints=Constraints(keep=[s.name for s in subscriptions if s.keep]))
    docs: list[Doc] = []
    for sub in subscriptions:
        docs.append(Doc(id=f"sub:{sub.name}", kind="subscription", service=sub.name, text=subscription_text(sub),
                        source="your list"))
        service = service_of(sub)
        if service is not None:
            docs.append(Doc(id=f"catalog:{service.id}", kind="catalog", service=sub.name, text=catalog_text(service),
                            source="catalog"))
        if progress:
            progress(f"Terms of service: {sub.name}")
        doc = None
        if terms and sub.name in terms:
            from types import SimpleNamespace

            doc = SimpleNamespace(text=terms[sub.name], source="eval fixture")
        else:
            doc = terms_document(sub, fetch)
        if doc is None:
            data.terms_missing.append(sub.name)
            continue
        data.terms_found.append(sub.name)
        for number, piece in enumerate(chunk_text(doc.text, settings.chunk_chars, settings.chunk_overlap)):
            docs.append(Doc(id=f"terms:{sub.name}#{number}", kind="terms", service=sub.name, text=piece,
                            source=doc.source))
    if progress:
        progress("Building the knowledge index (RAG)…")
    index = Index(docs)
    index.save(folder / "rag")
    data.embedder = index.embedder_name
    data.save(folder)
    return data


def set_goal(folder: Path, goal: str, constraints: Constraints) -> SessionData:
    data = SessionData.load(folder)
    data.goal = goal
    data.constraints = constraints
    data.save(folder)
    return data


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
