"""Slider answers -> weights and the decision threshold through fuzzy inference (core/fuzzy.py).

Scale (5 steps): not necessarily -1 | rather not -0.5 | neutral 0 | rather yes +0.5 | mostly +1.
"Neutral" does not change the base settings. An answer turns into a weight MULTIPLIER (approx. x0.65 .. x1.35),
so even extreme answers neither switch off nor dominate any factor.

- value / usage / price -> keep-score weights (value for money, usage, price),
- aggressiveness        -> cancellation threshold (0.25 careful .. 0.5 bold); slightly strengthens usage and price,
- duplicates            -> how firmly to remove overlapping services,
- penalty               -> avoiding penalties.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from core.fuzzy import ANSWER_LEVELS, ANSWER_TO_CUT, ANSWER_TO_MULTIPLIER, CUT, MULTIPLIER, Rule, answer_variable, infer
from core.models import Preferences, Weights

NAME = "fuzzy_preferences"
LABEL = "Setting weights (fuzzy logic)"
CRITICAL = True

KEYS = ("value", "duplicates", "usage", "aggressiveness", "penalty", "price")
VARIABLES = {key: answer_variable(key) for key in KEYS}
LABELS = [label for label, _ in ANSWER_LEVELS]
NAMES = {"value": "Value for money", "duplicates": "Overlapping services", "usage": "Rarely used",
         "aggressiveness": "Cutting boldness", "penalty": "Avoiding penalties", "price": "Price"}


def _identity(key: str) -> list[Rule]:
    return [Rule([(key, label)], ANSWER_TO_MULTIPLIER[label]) for label in LABELS]


def _with_aggressiveness(key: str) -> list[Rule]:
    """Boldness slightly shifts the 'saving' factors when the user has no opinion about them."""
    return _identity(key) + [
        Rule([("aggressiveness", "mostly"), (key, "neutral")], "a bit more"),
        Rule([("aggressiveness", "not necessarily"), (key, "neutral")], "a bit less"),
    ]


WEIGHT_RULES = {"value": _identity("value"), "usage": _with_aggressiveness("usage"),
                "price": _with_aggressiveness("price")}
CUT_RULES = [Rule([("aggressiveness", label)], ANSWER_TO_CUT[label]) for label in LABELS]


class Input(BaseModel):
    answers: dict[str, float]
    preferences: Preferences = Field(default_factory=Preferences)


class Output(BaseModel):
    preferences: Preferences
    multipliers: dict[str, float] = Field(default_factory=dict)
    explanation: list[str] = Field(default_factory=list)


def _snap(value: float) -> float:
    """Only 5 steps: -1, -0.5, 0, 0.5, 1."""
    return min((v for _, v in ANSWER_LEVELS), key=lambda level: abs(level - value))


def run(inp: Input) -> Output:
    answers = {k: _snap(float(inp.answers.get(k, 0.0))) for k in KEYS}
    base = inp.preferences
    multipliers = {key: round(infer(answers, VARIABLES, rules, MULTIPLIER), 3) for key, rules in WEIGHT_RULES.items()}
    cut = round(infer(answers, VARIABLES, CUT_RULES, CUT), 3)

    w = base.weights
    weights = Weights(value=round(w.value * multipliers["value"], 3), usage=round(w.usage * multipliers["usage"], 3),
                      price=round(w.price * multipliers["price"], 3))
    dedupe = answers["duplicates"] if "duplicates" in inp.answers else base.dedupe
    penalty = answers["penalty"]
    avoid_penalties = base.avoid_penalties if penalty == 0 or "penalty" not in inp.answers else penalty > 0

    prefs = base.model_copy(update={
        "weights": weights, "cut_threshold": cut, "dedupe": dedupe, "avoid_penalties": avoid_penalties,
        "answers": {k: answers[k] for k in inp.answers if k in KEYS},
    })
    explanation = [f"{NAMES[k]}: {LABELS[[v for _, v in ANSWER_LEVELS].index(answers[k])]}"
                   for k in KEYS if k in inp.answers]
    return Output(preferences=prefs, multipliers=multipliers, explanation=explanation)
