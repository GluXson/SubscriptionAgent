"""Zapis zdarzen do logs/traces/run_<id>.jsonl (toole, zadania LLM, etapy)."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from core.paths import paths
from core.redact import redact

_lock = threading.Lock()
_run_id = "startup"


def start_run(run_id: str | None = None) -> str:
    global _run_id
    _run_id = run_id or uuid.uuid4().hex[:10]
    return _run_id


def run_id() -> str:
    return _run_id


def log_event(event: str, **fields: Any) -> None:
    record = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "run": _run_id,
        "event": event,
        **redact(fields),
    }
    line = json.dumps(record, ensure_ascii=False)
    with _lock:
        paths.traces.mkdir(parents=True, exist_ok=True)
        with (paths.traces / f"run_{_run_id}.jsonl").open("a", encoding="utf-8") as out:
            out.write(line + "\n")
