"""What the model is doing right now - for the "Model is thinking… 12 s" indicator in the chat window.

LLMTask.run wraps every model call in `ACTIVITY.track(task_name)`. The UI keeps asking
`ACTIVITY.current()` and shows what the model is working on and for how many seconds.
"""

from __future__ import annotations

import itertools
import threading
import time
from contextlib import contextmanager

LABELS = {
    "classify_domains": "Recognising services from history",
    "extract_image": "Reading an image",
    "extract_invoice": "Reading an invoice",
    "extract_terms": "Reading terms of service",
    "parse_preferences": "Analysing your goal",
    "parse_corrections": "Analysing the correction",
    "group_services": "Checking which services overlap",
    "suggest_goals": "Preparing suggestions",
    "summarize_preferences": "Summarising the settings",
    "explain_result": "Writing the explanation",
    "verify_explanation": "Checking the explanation",
}


class Activity:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ids = itertools.count()
        self._active: dict[int, tuple[str, float]] = {}

    @contextmanager
    def track(self, task: str):
        key = next(self._ids)
        with self._lock:
            self._active[key] = (task, time.monotonic())
        try:
            yield
        finally:
            with self._lock:
                self._active.pop(key, None)

    def current(self) -> tuple[str, float] | None:
        """(label, seconds) of the longest-running call or None."""
        with self._lock:
            if not self._active:
                return None
            task, started = min(self._active.values(), key=lambda item: item[1])
        return LABELS.get(task, "The model is working"), time.monotonic() - started


ACTIVITY = Activity()
