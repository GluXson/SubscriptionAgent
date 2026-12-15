"""Summary of the settings for the user (instead of a list of multipliers).

The model writes 2-4 sentences from facts (summarize_preferences task, validated). Without the model
or after failed validation - a template description, also without technical values and amounts.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from core.fuzzy import ANSWER_LEVELS, CUT
from core.models import Preferences
from llm.tasks.summarize_preferences import SummarizePreferences, SummaryInput

NAME = "summarize_preferences"
LABEL = "Settings summary"
CRITICAL = False
USES_LLM = True

TOPICS = {"value": "value for money", "duplicates": "services that overlap", "usage": "rarely used services",
          "aggressiveness": "bold cutting", "price": "price", "penalty": "avoiding penalties"}
BOLDNESS = {"carefully": "carefully - only the obvious", "fairly carefully": "fairly carefully",
            "moderately": "moderately", "fairly boldly": "fairly boldly", "boldly": "boldly"}


class Input(BaseModel):
    preferences: Preferences


class Output(BaseModel):
    text: str
    source: Literal["llm", "template"]


def _answer_word(value: float) -> str:
    return min(ANSWER_LEVELS, key=lambda level: abs(level[1] - value))[0]


def _boldness(prefs: Preferences) -> str:
    memberships = CUT.memberships(prefs.cut_threshold)
    return BOLDNESS[max(memberships, key=memberships.get)]


def facts_for(prefs: Preferences) -> dict:
    return {
        "main_criterion": "how much the service gives for its price, then how often you use it",
        "how_to_cut": _boldness(prefs),
        "overlapping": "the best one of them stays" if prefs.dedupe > -0.75 else "stay, except in the bolder variant",
        "keep": list(prefs.keep),
        "penalties": "avoid penalties for early cancellation" if prefs.avoid_penalties else "penalties are acceptable",
        "answers": {TOPICS[k]: _answer_word(v) for k, v in prefs.answers.items() if k in TOPICS},
        "variants": "always two: balanced and thriftier",
    }


def template_summary(prefs: Preferences) -> str:
    parts = [f"I will judge each service mainly by how much it gives for its price, and then by how often "
             f"you use it. I cut {_boldness(prefs)}."]
    if prefs.dedupe > -0.75:
        parts.append("Of the services that overlap (e.g. several series platforms), I'll keep the best one.")
    topics = {k: v for k, v in prefs.answers.items() if k in TOPICS and k not in ("penalty", "aggressiveness")}
    important = [TOPICS[k] for k, v in topics.items() if v >= 0.5]
    minor = [TOPICS[k] for k, v in topics.items() if v <= -0.5]
    if important:
        parts.append("I pay particular attention to: " + ", ".join(important) + ".")
    if minor:
        parts.append("Less important to you: " + ", ".join(minor) + ".")
    if prefs.keep:
        parts.append("I won't touch: " + ", ".join(prefs.keep) + ".")
    parts.append("I skip services with a penalty for early cancellation." if prefs.avoid_penalties
                 else "A penalty for early cancellation does not exclude a service.")
    parts.append("I'll show two variants: balanced and thriftier.")
    return " ".join(parts)


def run(inp: Input) -> Output:
    facts = facts_for(inp.preferences)
    result = SummarizePreferences().run(SummaryInput(facts=facts))
    if result.source == "llm" and result.value:
        return Output(text=result.value, source="llm")
    return Output(text=template_summary(inp.preferences), source="template")
