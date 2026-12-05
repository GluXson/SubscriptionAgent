"""Co model robi w tej chwili - dla wskaznika "Model mysli… 12 s" w oknie czatu.

LLMTask.run otacza kazde wywolanie modelu `ACTIVITY.track(nazwa_zadania)`. UI co chwile pyta
`ACTIVITY.current()` i pokazuje, nad czym model pracuje i od ilu sekund.
"""

from __future__ import annotations

import itertools
import threading
import time
from contextlib import contextmanager

LABELS = {
    "classify_domains": "Rozpoznaję serwisy z historii",
    "extract_image": "Czytam obraz",
    "extract_invoice": "Czytam fakturę",
    "extract_terms": "Czytam regulamin",
    "parse_preferences": "Analizuję Twój cel",
    "parse_corrections": "Analizuję poprawkę",
    "group_services": "Sprawdzam, które usługi się dublują",
    "suggest_goals": "Przygotowuję propozycje",
    "summarize_preferences": "Podsumowuję ustawienia",
    "explain_result": "Piszę uzasadnienie",
    "verify_explanation": "Sprawdzam uzasadnienie",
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
        """(etykieta, sekundy) najdluzej trwajacego wywolania albo None."""
        with self._lock:
            if not self._active:
                return None
            task, started = min(self._active.values(), key=lambda item: item[1])
        return LABELS.get(task, "Model pracuje"), time.monotonic() - started


ACTIVITY = Activity()
