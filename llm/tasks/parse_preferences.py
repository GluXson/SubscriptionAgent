"""Zadanie LLM: cel uzytkownika tekstem -> ustawienia poczatkowe suwakow, unikanie kar, uslugi do zachowania.

Cel nie opiera sie na kwocie - kwoty z tekstu nie sa uzywane. Python sprawdza, ze uslugi "keep"
sa na liscie i wspomniane w tekscie, a "duplicates" wynika ze slow o dublowaniu.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from core.textutil import fold, match_name
from llm.task import LLMTask

Level = Literal[-1.0, -0.5, 0.0, 0.5, 1.0]
DUPLICATE_WORDS = ("jedn", "ogranicz", "dubl", "powiel", "kilku", "nakladaj", "zamiast")


class PrefsInput(BaseModel):
    text: str
    subscriptions: list[str]


class PrefsOutput(BaseModel):
    avoid_penalties: bool | None = None
    aggressiveness: Level | None = None
    duplicates: Level | None = None
    usage: Level | None = None
    keep: list[str] = []


class ParsePreferences(LLMTask[PrefsInput, PrefsOutput]):
    name = "parse_preferences"
    prompt = "parse_preferences"
    output_model = PrefsOutput
    max_tokens = 250
    max_attempts = 3

    def validate(self, inp: PrefsInput, out: PrefsOutput) -> list[str]:
        problems = []
        folded = fold(inp.text)
        if out.duplicates and out.duplicates > 0 and not any(w in folded for w in DUPLICATE_WORDS):
            problems.append("duplicates > 0 tylko, gdy uzytkownik mowi o dublowaniu albo jednej usludze danego rodzaju.")
        for name in out.keep:
            matched = match_name(name, inp.subscriptions)
            if matched is None:
                problems.append(f"keep: '{name}' nie ma na liscie subskrypcji.")
            elif fold(matched).split()[0].rstrip("+")[:5] not in folded:
                problems.append(f"keep: uzytkownik nie wspomnial o '{matched}'.")
        return problems
