"""The data the agent may answer from: a list of subscriptions and their terms-of-service texts.

A Case comes either from a JSON fixture (evaluation, MCP server, CLI) or from the running app
(the subscriptions the user confirmed + their terms files in data/terms).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from core.models import Subscription
from core.paths import ROOT

DEFAULT_CASE = ROOT / "eval" / "fixtures" / "case.json"


@dataclass
class Case:
    subscriptions: list[Subscription]
    terms: dict[str, str] = field(default_factory=dict)  # subscription name -> full terms text
    categories: dict[str, str] = field(default_factory=dict)  # subscription name -> category (e.g. "music streaming")
    last_used: dict[str, date] = field(default_factory=dict)
    today: date = field(default_factory=date.today)
    source: str = "app"

    def names(self) -> list[str]:
        return [s.name for s in self.subscriptions]

    @classmethod
    def from_file(cls, path: str | Path | None = None) -> Case:
        path = Path(path or os.environ.get("SUBAGENT_CASE") or DEFAULT_CASE)
        raw = json.loads(path.read_text(encoding="utf-8"))
        subs, categories, last_used = [], {}, {}
        for item in raw["subscriptions"]:
            subs.append(Subscription(
                name=item["name"], price=Decimal(item["price"]), period=item["period"],
                currency=item.get("currency", "PLN"), plan=item.get("plan"),
                contract=item.get("contract", "unknown"), source="user",
            ))
            categories[item["name"]] = item.get("category", "")
            if item.get("last_used"):
                last_used[item["name"]] = date.fromisoformat(item["last_used"])
        terms = {name: (path.parent / "terms" / file).read_text(encoding="utf-8")
                 for name, file in raw.get("terms", {}).items()}
        return cls(subs, terms, categories, last_used, date.fromisoformat(raw.get("today", date.today().isoformat())),
                   source=str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path))

    @classmethod
    def from_app(cls, subscriptions: list[Subscription], categories: dict[str, str] | None = None) -> Case:
        """The running app: confirmed subscriptions + data/terms/<slug>.* files (same lookup as terms_rag)."""
        from tools.scripts.terms_rag.sources import from_user_folder

        terms = {}
        for sub in subscriptions:
            doc = from_user_folder(sub.name)
            if doc is not None:
                terms[sub.name] = doc.text
        last_used = {s.name: s.usage.last_used for s in subscriptions if s.usage and s.usage.last_used}
        return cls(list(subscriptions), terms, categories or {}, last_used, source="app")
