"""Sliders always come after the goal: the model picks 1-5 indicators from the catalog (choose_indicators), Python checks they make sense.

An indicator is offered only when it matters for the user's data: without usage data
we do not ask about usage, without overlapping services - about overlaps, without contracts with a penalty - about penalties.
Without the model or after failed validation the choice is made by rules (PRIORITY order). Initial slider
position: from the goal (parse_preferences) or from the model.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from core.fuzzy import ANSWER_LEVELS
from core.models import Preferences, Subscription
from llm.tasks.choose_indicators import ChooseIndicators, IndicatorsInput

NAME = "preference_questions"
LABEL = "Choosing indicators (sliders)"
CRITICAL = True
USES_LLM = True

INDICATORS = {
    "value": ("Should decisions be based mainly on how much a service gives for its price?",
              "High: value for money counts more than how often you use it."),
    "duplicates": ("Should overlapping services be removed?",
                   "High: of the services for the same thing (e.g. series) only the best one stays."),
    "usage": ("Should services you rarely use be cancelled?",
              "High: rarely used services are cancelled sooner."),
    "aggressiveness": ("How boldly to cut?",
                       "High: more services are cancelled; low: only the obvious ones."),
    "penalty": ("Should cancellations that carry a penalty or loss of a paid period be avoided?",
                "High: contracts with a penalty stay."),
    "price": ("Should the most expensive services be reviewed first?",
              "High: price weighs more in the decision."),
}
PRIORITY = ("value", "duplicates", "aggressiveness", "usage", "penalty", "price")


class Question(BaseModel):
    key: str
    question: str
    help: str
    default: float = 0.0


class Input(BaseModel):
    subscriptions: list[Subscription]
    preferences: Preferences = Field(default_factory=Preferences)
    goal: str = ""


class Output(BaseModel):
    questions: list[Question]
    levels: list[str] = Field(default_factory=lambda: [label for label, _ in ANSWER_LEVELS])
    skipped: dict[str, str] = Field(default_factory=dict)
    source: Literal["llm", "rules"] = "rules"


def available(subs: list[Subscription]) -> tuple[dict[str, str], dict[str, str], dict]:
    from tools.scripts.service_overlaps import find

    overlaps = find(subs)
    with_usage = [s for s in subs if s.usage and (s.usage.active_days_90 is not None
                                                  or s.usage.days_since_last_use is not None)]
    commitments = [s.name for s in subs if s.contract in ("annual", "annual_with_penalty")]
    priced = [s for s in subs if s.price]
    checks = {
        "value": (True, ""),
        "duplicates": (bool(overlaps.groups), "no services overlap"),
        "usage": (bool(with_usage), "no usage data"),
        "aggressiveness": (True, ""),
        "penalty": (bool(commitments), "no contracts with a commitment"),
        "price": (len(priced) >= 2, "too few services with an amount"),
    }
    ok = {k: INDICATORS[k][0] for k in PRIORITY if checks[k][0]}
    skipped = {k: checks[k][1] for k in PRIORITY if not checks[k][0]}
    data = {
        "services": len(subs),
        "usage_data": f"{len(with_usage)} z {len(subs)}",
        "dubluja_sie": [f"{g.need}: {', '.join(g.members)}" for g in overlaps.groups],
        "contracts_with_commitment": commitments,
    }
    return ok, skipped, data


def _rules(keys: list[str]) -> list[str]:
    return [k for k in PRIORITY if k in keys][:5]


def run(inp: Input) -> Output:
    keys, skipped, data = available(inp.subscriptions)
    starts = dict(inp.preferences.answers)
    why: dict[str, str] = {}
    chosen, source = _rules(list(keys)), "rules"

    result = ChooseIndicators().run(IndicatorsInput(goal=inp.goal, available=keys, data=data))
    if result.source == "llm" and result.value is not None:
        chosen, source = [c.key for c in result.value.indicators], "llm"
        for c in result.value.indicators:
            why[c.key] = c.why.strip()
            starts.setdefault(c.key, float(c.start))

    questions = [Question(key=k, question=INDICATORS[k][0], help=why.get(k) or INDICATORS[k][1],
                          default=float(starts.get(k, 0.0))) for k in chosen]
    return Output(questions=questions, skipped=skipped, source=source)
