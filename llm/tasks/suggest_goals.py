"""Dwa kafelki z propozycja celu (pod pytaniem "Co chcesz osiagnac?") - bez kwot.

Model nazywa i formuluje dwie rozne obserwacje z hints; walidacja pilnuje: brak kwot i liczb,
po polsku, "po jednej" tylko przy dublujacych sie uslugach, nie rezygnujemy z uslug "zostaw".
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field

from core.intent import wants_one_per_need
from core.textutil import find_amounts, fold, mentions, numbers_in
from llm.task import LLMTask

POLISH = re.compile(r"[ąćęłńóśźż]", re.IGNORECASE)
CANCEL_WORDS = ("rezygn", "anul", "usun", "wylacz", "zrezygn")


class GoalsInput(BaseModel):
    facts: dict


class GoalTile(BaseModel):
    title: str = Field(description="2-5 slow")
    goal: str = Field(description="Jedno zdanie w 1. osobie, bez kwot")


class GoalsOutput(BaseModel):
    tiles: list[GoalTile]


class SuggestGoals(LLMTask[GoalsInput, GoalsOutput]):
    name = "suggest_goals"
    prompt = "suggest_goals"
    output_model = GoalsOutput
    max_tokens = 300

    def render(self, inp: GoalsInput) -> str:
        return json.dumps(inp.facts, ensure_ascii=False, indent=2, default=str)

    def validate(self, inp: GoalsInput, out: GoalsOutput) -> list[str]:
        problems: list[str] = []
        if len(out.tiles) != 2:
            return ["Podaj dokladnie 2 propozycje."]
        if fold(out.tiles[0].title).strip() == fold(out.tiles[1].title).strip():
            problems.append("Propozycje musza sie roznic.")

        keep = [s["name"] for s in inp.facts.get("subscriptions", []) if s.get("zostaw")]
        has_overlap = any(h["kind"] == "overlap" for h in inp.facts.get("hints", []))
        for number, tile in enumerate(out.tiles, start=1):
            title, goal = tile.title.strip(), tile.goal.strip()
            if not 3 <= len(title) <= 40:
                problems.append(f"Propozycja {number}: title ma miec od 3 do 40 znakow.")
            if not 20 <= len(goal) <= 170:
                problems.append(f"Propozycja {number}: goal ma miec od 20 do 170 znakow.")
            if re.search(r"https?://|[{}\[\]`#*]", title + goal):
                problems.append(f"Propozycja {number}: zwykly tekst, bez linkow i formatowania.")
            if find_amounts(goal, require_currency=True) or numbers_in(title + " " + goal):
                problems.append(f"Propozycja {number}: bez kwot i liczb - cel nie opiera sie na kwocie.")
            if wants_one_per_need(goal) and not has_overlap:
                problems.append(f"Propozycja {number}: 'po jednej' pasuje tylko, gdy uslugi sie dubluja.")
            if not POLISH.search(title + goal) and " sie " not in f" {fold(goal)} ":
                problems.append(f"Propozycja {number}: pisz po polsku.")
            folded = fold(goal)
            for name in keep:
                if mentions(goal, name) and any(word in folded for word in CANCEL_WORDS):
                    problems.append(f"Propozycja {number}: {name} jest oznaczona 'zostaw' - nie proponuj rezygnacji.")
        return problems
