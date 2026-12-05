"""Zadanie LLM: ktore wskazniki (1-5) pokazac uzytkownikowi jako suwaki i od jakiego ustawienia zaczac.

Model wybiera tylko z podanej listy (dostepne dla danych uzytkownika) i podaje krotkie "dlaczego".
Ustawienie poczatkowe musi wynikac z celu - bez celu "obojetne" (0).
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field

from core.textutil import fold
from llm.task import LLMTask

Level = Literal[-1.0, -0.5, 0.0, 0.5, 1.0]


class IndicatorsInput(BaseModel):
    goal: str
    available: dict[str, str]
    data: dict


class Chosen(BaseModel):
    key: str
    start: Level
    why: str


class IndicatorsOutput(BaseModel):
    indicators: list[Chosen] = Field(min_length=1, max_length=5)


class ChooseIndicators(LLMTask[IndicatorsInput, IndicatorsOutput]):
    name = "choose_indicators"
    prompt = "choose_indicators"
    output_model = IndicatorsOutput
    max_tokens = 500
    max_attempts = 3

    def render(self, inp: IndicatorsInput) -> str:
        return json.dumps(inp.model_dump(), ensure_ascii=False, indent=2)

    def validate(self, inp: IndicatorsInput, out: IndicatorsOutput) -> list[str]:
        problems = []
        keys = [c.key for c in out.indicators]
        unknown = [k for k in keys if k not in inp.available]
        if unknown:
            problems.append(f"Wybieraj tylko z available: {sorted(inp.available)}. Nieznane: {unknown}.")
        if len(set(keys)) != len(keys):
            problems.append("Kazdy wskaznik co najwyzej raz.")
        if not 1 <= len(keys) <= 5:
            problems.append("Wybierz od 1 do 5 wskaznikow.")
        for chosen in out.indicators:
            if not chosen.why.strip() or len(chosen.why) > 110:
                problems.append(f"{chosen.key}: why to jedno krotkie zdanie (do 110 znakow).")
        if not inp.goal.strip() or len(fold(inp.goal)) < 3:
            moved = [c.key for c in out.indicators if c.start != 0]
            if moved:
                problems.append(f"Bez celu start ma byc 0 (obojetne): {moved}.")
        return problems
