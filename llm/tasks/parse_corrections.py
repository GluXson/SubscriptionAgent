"""Zadanie LLM: poprawki do zestawienia wpisane tekstem -> lista zmian (update / remove / add)."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from core.catalog import MONTHLY_WORDS, YEARLY_WORDS
from core.textutil import fold, match_name, numbers_in
from llm.task import LLMTask


class CorrectionsInput(BaseModel):
    text: str
    subscriptions: list[dict]


class ChangeOut(BaseModel):
    action: Literal["update", "remove", "add"]
    name: str
    price: float | None = None
    period: Literal["monthly", "yearly"] | None = None
    plan: str | None = None


class CorrectionsOutput(BaseModel):
    changes: list[ChangeOut]


class ParseCorrections(LLMTask[CorrectionsInput, CorrectionsOutput]):
    name = "parse_corrections"
    prompt = "parse_corrections"
    output_model = CorrectionsOutput
    max_tokens = 600
    max_attempts = 3

    def validate(self, inp: CorrectionsInput, out: CorrectionsOutput) -> list[str]:
        problems = []
        names = [s["name"] for s in inp.subscriptions]
        numbers = numbers_in(inp.text)
        for change in out.changes:
            if change.action in {"update", "remove"} and match_name(change.name, names) is None:
                problems.append(f"'{change.name}' nie ma na liscie subskrypcji.")
            if change.action == "add" and change.price is None:
                problems.append(f"Dla dodania '{change.name}' potrzebna jest cena.")
            if change.price is not None and Decimal(str(change.price)).normalize() not in numbers:
                problems.append(f"Cena {change.price} nie wystepuje w wiadomosci uzytkownika.")
            words = YEARLY_WORDS if change.period == "yearly" else MONTHLY_WORDS
            if change.period is not None and not words.search(fold(f"{inp.text} {change.plan or ''}")):
                problems.append(f"{change.name}: okres {change.period} nie wynika z wiadomosci - podaj null.")
            if change.action == "update" and change.price is None and change.period is None and not change.plan:
                problems.append(f"{change.name}: update bez zadnej zmiany - podaj cene, okres albo plan.")
        return problems
