"""LLM task: the user's goal as text -> initial slider settings, penalty avoidance, services to keep.

The goal is not based on an amount - amounts from the text are not used. Python checks that "keep" services
are on the list and mentioned in the text, and that "duplicates" follows from words about overlaps.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from core.textutil import fold, match_name
from llm.task import LLMTask

Level = Literal[-1.0, -0.5, 0.0, 0.5, 1.0]
DUPLICATE_WORDS = ("one", "single", "limit", "overlap", "duplicat", "redundan", "several", "instead")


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
            problems.append("duplicates > 0 only when the user talks about overlaps or one service of a kind.")
        for name in out.keep:
            matched = match_name(name, inp.subscriptions)
            if matched is None:
                problems.append(f"keep: '{name}' is not on the subscription list.")
            elif fold(matched).split()[0].rstrip("+")[:5] not in folded:
                problems.append(f"keep: the user did not mention '{matched}'.")
        return problems
