"""Storing user data in data/ (SQLite + files). Tools do not write to data/ - main does."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, TypeAdapter

from core.paths import paths

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'start',
    finished INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS checkpoints (
    session_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    created TEXT NOT NULL,
    payload TEXT NOT NULL
);
"""

_ANY = TypeAdapter(Any)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _to_json(payload: Any) -> str:
    if isinstance(payload, BaseModel):
        return payload.model_dump_json()
    return _ANY.dump_json(payload).decode("utf-8")


class Storage:
    def __init__(self, db: Path | None = None):
        self.db = db or paths.db
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db)

    def new_session(self) -> str:
        session_id = uuid.uuid4().hex[:10]
        with self._connect() as conn:
            conn.execute("INSERT INTO sessions (id, created, updated) VALUES (?, ?, ?)",
                         (session_id, _now(), _now()))
        return session_id

    def checkpoint(self, session_id: str, stage: str, payload: Any) -> None:
        """Saves the state after a stage - the basis for resuming an interrupted session."""
        with self._connect() as conn:
            conn.execute("INSERT INTO checkpoints VALUES (?, ?, ?, ?)",
                         (session_id, stage, _now(), _to_json(payload)))
            conn.execute("UPDATE sessions SET stage = ?, updated = ? WHERE id = ?",
                         (stage, _now(), session_id))

    def finish(self, session_id: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE sessions SET finished = 1, updated = ? WHERE id = ?", (_now(), session_id))

    def load_checkpoint(self, session_id: str, stage: str) -> Any | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload FROM checkpoints WHERE session_id = ? AND stage = ? ORDER BY rowid DESC LIMIT 1",
                (session_id, stage),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def save_upload(self, filename: str, content: bytes, kind: str = "invoices") -> Path:
        folder = paths.data / kind
        folder.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^\w.\- ]", "_", Path(filename).name)[:100] or "file"
        target = folder / f"{datetime.now():%Y%m%d_%H%M%S}_{safe}"
        target.write_bytes(content)
        return target


def wipe_cache() -> None:
    if paths.cache.exists():
        shutil.rmtree(paths.cache, ignore_errors=True)
    paths.ensure()


def wipe_user_data() -> None:
    if paths.data.exists():
        shutil.rmtree(paths.data, ignore_errors=True)
    wipe_cache()
    paths.ensure()
