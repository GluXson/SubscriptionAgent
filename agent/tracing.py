"""JSONL traces of agent runs: traces/<kind>/<run_id>.jsonl (one event per line).

Unlike logs/ (runtime logs of the app, ignored by git), traces/ is meant to be committed: every evaluation run
writes here, so a reviewer can follow each decision, tool call, observation and validation error.

Usage: an event may carry `usage` (provider, model, input/output tokens, model time, cost); the tracer sums it and
every `run_end` gets `usage_total` - so each trace records the model provider, tokens, cost and response time.
Local Ollama costs 0 USD; the offline rule policy records provider "none (offline rules)" and 0 tokens.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.paths import ROOT
from core.redact import redact

TRACES = ROOT / "traces"


class Tracer:
    def __init__(self, kind: str, run_id: str | None = None, directory: Path | None = None, enabled: bool = True):
        self.kind = kind
        self.run_id = run_id or uuid.uuid4().hex[:10]
        self.enabled = enabled
        self.file = (directory or TRACES / kind) / f"{self.run_id}.jsonl"
        self.started = time.perf_counter()
        self.events: list[dict] = []
        self.totals = {"providers": [], "calls": 0, "input_tokens": 0, "output_tokens": 0, "model_ms": 0.0,
                       "cost_usd": 0.0}

    def add_usage(self, usage: dict | None) -> None:
        if not usage:
            return
        provider = usage.get("provider", "")
        if provider and provider not in self.totals["providers"]:
            self.totals["providers"].append(provider)
        self.totals["calls"] += usage.get("calls", 0)
        for key in ("input_tokens", "output_tokens", "model_ms", "cost_usd"):
            self.totals[key] = round(self.totals[key] + usage.get(key, 0), 4)

    def event(self, name: str, **fields: Any) -> None:
        self.add_usage(fields.get("usage"))
        if name == "run_end":
            fields["usage_total"] = {**self.totals, "wall_ms": round((time.perf_counter() - self.started) * 1000, 1)}
        record = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "t_ms": round((time.perf_counter() - self.started) * 1000, 1),
            "run": self.run_id,
            "kind": self.kind,
            "event": name,
            **json.loads(json.dumps(redact(fields), default=str)),
        }
        self.events.append(record)
        if self.enabled:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            with self.file.open("a", encoding="utf-8") as out:
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
