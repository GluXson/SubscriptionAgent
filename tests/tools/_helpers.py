"""Helpers for tool tests: FakeLLM, history database generators, data factories."""

from __future__ import annotations

import json
import sqlite3
import zlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from core.models import Preferences, ScoredSubscription, Subscription, UsageSummary
from core.textutil import fold
from llm.client import LLMError

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def recorded(name: str) -> dict:
    """A recorded model answer from tests/fixtures/llm/<name>.json."""
    return json.loads((FIXTURES / "llm" / f"{name}.json").read_text(encoding="utf-8"))


def hash_vector(text: str, dims: int = 256) -> list[float]:
    """Deterministic 'embedding': a bag of words (5-letter stems) hashed into a vector."""
    vector = [0.0] * dims
    for word in fold(text).split():
        word = "".join(c for c in word if c.isalnum())
        if len(word) > 2:
            vector[zlib.crc32(word[:5].encode()) % dims] += 1.0
    return vector


class FakeLLM:
    """Replaces Ollama in tests. Answers are set per task: fake.respond(task, answer1, answer2...)."""

    model = "fake-model"
    embed_model = "fake-embed"
    vision_model = ""

    def __init__(self) -> None:
        self.responses: dict[str, list] = {}
        self.calls: list[tuple[str, list[dict]]] = []
        self.images: list[str] = []

    def respond(self, task: str, *answers) -> FakeLLM:
        self.responses[task] = list(answers)
        return self

    def calls_for(self, task: str) -> int:
        return sum(1 for name, _ in self.calls if name == task)

    def chat(self, messages, *, schema=None, images=None, model=None, task="", max_tokens=None):
        self.calls.append((task, messages))
        self.images.extend(images or [])
        queue = self.responses.get(task)
        if not queue:
            raise LLMError(f"FakeLLM: no answer for task {task}")
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)

    def embed(self, texts, *, model=None):
        return [hash_vector(t) for t in texts]


def make_chromium_history(path: Path, rows: list[tuple[str, datetime]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT);
        CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER);
    """)
    epoch = datetime(1601, 1, 1, tzinfo=timezone.utc)
    for i, (url, moment) in enumerate(rows, start=1):
        conn.execute("INSERT INTO urls VALUES (?, ?)", (i, url))
        conn.execute("INSERT INTO visits (url, visit_time) VALUES (?, ?)",
                     (i, int((moment - epoch).total_seconds() * 1_000_000)))
    conn.commit()
    conn.close()
    return path


def make_firefox_history(path: Path, rows: list[tuple[str, datetime]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE moz_places (id INTEGER PRIMARY KEY, url TEXT);
        CREATE TABLE moz_historyvisits (id INTEGER PRIMARY KEY, place_id INTEGER, visit_date INTEGER);
    """)
    for i, (url, moment) in enumerate(rows, start=1):
        conn.execute("INSERT INTO moz_places VALUES (?, ?)", (i, url))
        conn.execute("INSERT INTO moz_historyvisits (place_id, visit_date) VALUES (?, ?)",
                     (i, int(moment.timestamp() * 1_000_000)))
    conn.commit()
    conn.close()
    return path


def days_ago(days: float, hour: int = 0) -> datetime:
    return NOW - timedelta(days=days, hours=hour)


def sub(name: str, price: str | int | float, days: int | None = None, *, contract: str = "monthly",
        period: str = "monthly", active_90: int | None = None, trend: float | None = None) -> Subscription:
    usage = None
    if days is not None:
        usage = UsageSummary(
            days_since_last_use=days,
            active_days_90=active_90 if active_90 is not None else (0 if days > 90 else 10),
            trend=trend if trend is not None else (-1.0 if days > 90 else 0.0),
        )
    return Subscription(name=name, price=Decimal(str(price)), period=period, contract=contract,
                        usage=usage, source="user")  # type: ignore[arg-type]


def user_case() -> list[Subscription]:
    """The case from the bug report: three series platforms, YouTube Premium (music), Xbox without usage data."""
    return [
        sub("Netflix", 49, 2, active_90=25),
        sub("HBO Max", 39.99, 170, active_90=0),
        sub("Disney+", 37.99, 40, active_90=3),
        sub("YouTube Premium", 29.99, 0, active_90=60),
        sub("Spotify", 26.99, 1, active_90=50),
        Subscription(name="Xbox Game Pass", price=Decimal(55), source="user"),
        sub("Adobe CC", 95, 200, contract="annual_with_penalty", active_90=0),
    ]


ASSESSMENT = {
    "services": [
        {"name": "Netflix", "does": "series and films", "known": True, "value": 4, "value_reason": "Big catalogue for a reasonable price."},
        {"name": "HBO Max", "does": "series and films", "known": True, "value": 3, "value_reason": "Good series, narrower catalogue."},
        {"name": "Disney+", "does": "series and films", "known": True, "value": 3, "value_reason": "Mainly family films."},
        {"name": "YouTube Premium", "does": "YouTube without ads and music", "known": True, "value": 4,
         "value_reason": "YouTube without ads together with music."},
        {"name": "Spotify", "does": "music streaming", "known": True, "value": 4, "value_reason": "Music and podcasts."},
        {"name": "Xbox Game Pass", "does": "game subscription", "known": True, "value": 4,
         "value_reason": "Hundreds of games in the subscription."},
        {"name": "Adobe CC", "does": "graphics software", "known": True, "value": 2,
         "value_reason": "An expensive bundle unless you work in graphics."},
    ],
    "groups": [{"need": "series and films", "members": ["Netflix", "HBO Max", "Disney+"]}],
}


def preferences(**changes) -> Preferences:
    data = dict(keep=["Spotify"], avoid_penalties=True)
    data.update(changes)
    return Preferences(**data)


def scored(item_list: list[Subscription], prefs: Preferences) -> list[ScoredSubscription]:
    from core.registry import tools

    return tools.call("scoring", subscriptions=item_list, preferences=prefs).items
