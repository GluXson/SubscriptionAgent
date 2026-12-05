"""Odpowiedzi z suwakow -> wagi i prog decyzji przez wnioskowanie rozmyte (core/fuzzy.py).

Skala (5 stopni): niekoniecznie -1 | raczej nie -0,5 | obojetne 0 | raczej tak +0,5 | przewaznie +1.
"Obojetne" nie zmienia ustawien bazowych. Odpowiedz zamienia sie na MNOZNIK wagi (ok. x0,65 .. x1,35),
wiec nawet skrajne odpowiedzi nie wylaczaja ani nie dominuja zadnego czynnika.

- value / usage / price -> wagi wyniku zachowania (wartosc do ceny, uzywanie, cena),
- aggressiveness        -> prog rezygnacji (0,25 ostroznie .. 0,5 smialo); lekko wzmacnia uzywanie i cene,
- duplicates            -> jak stanowczo usuwac dublujace sie uslugi,
- penalty               -> unikanie kar.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from core.fuzzy import ANSWER_LEVELS, ANSWER_TO_CUT, ANSWER_TO_MULTIPLIER, CUT, MULTIPLIER, Rule, answer_variable, infer
from core.models import Preferences, Weights

NAME = "fuzzy_preferences"
LABEL = "Ustalanie wag (logika rozmyta)"
CRITICAL = True

KEYS = ("value", "duplicates", "usage", "aggressiveness", "penalty", "price")
VARIABLES = {key: answer_variable(key) for key in KEYS}
LABELS = [label for label, _ in ANSWER_LEVELS]
NAMES = {"value": "Wartość do ceny", "duplicates": "Dublujące się usługi", "usage": "Rzadko używane",
         "aggressiveness": "Śmiałość cięcia", "penalty": "Unikanie kar", "price": "Cena"}


def _identity(key: str) -> list[Rule]:
    return [Rule([(key, label)], ANSWER_TO_MULTIPLIER[label]) for label in LABELS]


def _with_aggressiveness(key: str) -> list[Rule]:
    """Smialosc lekko przesuwa czynniki 'oszczednosciowe', gdy uzytkownik nie ma o nich zdania."""
    return _identity(key) + [
        Rule([("aggressiveness", "przeważnie"), (key, "obojętne")], "trochę więcej"),
        Rule([("aggressiveness", "niekoniecznie"), (key, "obojętne")], "trochę mniej"),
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
    """Tylko 5 stopni: -1, -0,5, 0, 0,5, 1."""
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
