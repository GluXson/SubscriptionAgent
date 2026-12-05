"""Podsumowanie celu i ustawien (po polsku, naturalnie) - przed pytaniem "Czy tak ma zostac?".

Walidacja: bez kwot i liczb spoza faktow, wszystkie uslugi "zostaw" wymienione,
zadnych wag/mnoznikow/progow ani wartosci w nawiasach.
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel

from core.textutil import fold, mentions, numbers_in
from llm.task import LLMTask
from llm.tasks.explain_result import allowed_numbers

TECHNICAL = ("mnoznik", "waga", "wagi", "wag ", "prog", "×", "score", "threshold", "fuzzy", "rozmyt")


class SummaryInput(BaseModel):
    facts: dict


class SummarizePreferences(LLMTask[SummaryInput, str]):
    name = "summarize_preferences"
    prompt = "summarize_preferences"
    output_model = None
    max_tokens = 220
    max_chars = 520
    max_attempts = 3

    def render(self, inp: SummaryInput) -> str:
        return json.dumps(inp.facts, ensure_ascii=False, indent=2, default=str)

    def validate(self, inp: SummaryInput, out: str) -> list[str]:
        problems = []
        folded = fold(out)
        if len(out) < 40:
            problems.append("Napisz 2-4 pelne zdania.")
        if any(word in folded for word in TECHNICAL) or re.search(r"\([^)]*\d[^)]*\)", out):
            problems.append("Bez wag, mnoznikow, progow i liczb w nawiasach - pisz zwyklym jezykiem.")
        extra = numbers_in(out) - allowed_numbers(inp.facts)
        if extra:
            problems.append(f"Liczby spoza faktow: {sorted(map(str, extra))}.")
        if re.search(r"\d\s*(zl|pln|zł)", out, re.I):
            problems.append("Bez kwot - cel nie opiera sie na kwocie.")
        missing = [name for name in inp.facts.get("zostaw", []) if not mentions(out, name)]
        if missing:
            problems.append(f"Wymien uslugi, ktore zostaja: {', '.join(missing)}.")
        if out.rstrip().endswith("?"):
            problems.append("Nie koncz pytaniem - pytanie dodaje aplikacja.")
        if re.search(r"^\s*[-*•]|\n\s*[-*•]", out):
            problems.append("Bez list - zwykle zdania.")
        return problems
