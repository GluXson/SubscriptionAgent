"""Two tiles with a suggested goal (under the question "What do you want to achieve?") - no amounts.

The model names and phrases two different observations from hints; validation ensures: no amounts or numbers,
English, "one of each" only for overlapping services, no cancelling of services marked "keep".
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field

from core.intent import wants_one_per_need
from core.textutil import find_amounts, fold, mentions, numbers_in
from llm.task import LLMTask

NON_ENGLISH = re.compile(r"[^\x00-\x7f\u2013\u2014\u2019\u201c\u201d]")
CANCEL_WORDS = ("cancel", "drop", "remove", "get rid", "unsubscribe", "switch off")


class GoalsInput(BaseModel):
    facts: dict


class GoalTile(BaseModel):
    title: str = Field(description="2-5 words")
    goal: str = Field(description="One first-person sentence, no amounts")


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
            return ["Give exactly 2 suggestions."]
        if fold(out.tiles[0].title).strip() == fold(out.tiles[1].title).strip():
            problems.append("The suggestions must differ.")

        keep = [s["name"] for s in inp.facts.get("subscriptions", []) if s.get("keep")]
        has_overlap = any(h["kind"] == "overlap" for h in inp.facts.get("hints", []))
        for number, tile in enumerate(out.tiles, start=1):
            title, goal = tile.title.strip(), tile.goal.strip()
            if not 3 <= len(title) <= 40:
                problems.append(f"Suggestion {number}: title must have 3 to 40 characters.")
            if not 20 <= len(goal) <= 170:
                problems.append(f"Suggestion {number}: goal must have 20 to 170 characters.")
            if re.search(r"https?://|[{}\[\]`#*]", title + goal):
                problems.append(f"Suggestion {number}: plain text, no links or formatting.")
            if find_amounts(goal, require_currency=True) or numbers_in(title + " " + goal):
                problems.append(f"Suggestion {number}: no amounts or numbers - the goal is not based on an amount.")
            if wants_one_per_need(goal) and not has_overlap:
                problems.append(f"Suggestion {number}: 'one of each' only fits when services overlap.")
            if NON_ENGLISH.search(title + goal):
                problems.append(f"Suggestion {number}: write in plain English.")
            folded = fold(goal)
            for name in keep:
                if mentions(goal, name) and any(word in folded for word in CANCEL_WORDS):
                    problems.append(f"Suggestion {number}: {name} is marked 'keep' - do not suggest cancelling it.")
        return problems
