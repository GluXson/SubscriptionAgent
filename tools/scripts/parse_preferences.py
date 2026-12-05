"""Rozumienie celu: reguly + model -> ustawienia poczatkowe suwakow, kary, uslugi do zachowania.

Cel nie opiera sie na kwocie (kwoty z tekstu sa pomijane). Z tekstu wynikaja tylko:
- ustawienia poczatkowe suwakow (answers): smialosc ciecia, dublujace sie, rzadko uzywane, kary,
- avoid_penalties,
- keep: uslugi, ktore uzytkownik chce zachowac (laczone z zaznaczeniem "Zostaw" na liscie).
Reguly maja pierwszenstwo; model uzupelnia to, czego reguly nie zrozumialy.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from core.intent import wants_one_per_need
from core.models import Preferences
from core.textutil import fold, match_name
from llm.tasks.parse_preferences import ParsePreferences, PrefsInput

NAME = "parse_preferences"
LABEL = "Rozumienie celu"
CRITICAL = True

MIN_WORDS = ("najmniej", "jak najmniej", "malo zmian", "minimum zmian", "niewiele", "ostroznie", "delikatnie")
MAX_WORDS = ("najwiecej", "jak najwiecej", "maksymal", "ile sie da", "wszystko co", "smialo", "agresywn", "tnij")
NO_PENALTY = ("bez kar", "nie chce kar", "unikaj kar", "zadnych kar", "nie chce placic kar")
PENALTY_OK = ("kary mi nie przeszkadzaja", "moge zaplacic kare", "kara nie problem", "kary nie problem")
UNUSED_WORDS = ("nie uzywam", "nieuzywan", "nie korzystam", "rzadko", "malo uzywam", "zapomnial")
KEEP_VERBS = re.compile(r"(zostaw\w*|zachow\w*|nie ruszaj\w*|nie rezygnuj\w*|nie chce rezygnowac z|nie oddam)")


class Input(BaseModel):
    text: str
    subscriptions: list[str] = Field(default_factory=list)
    defaults: Preferences | None = None


class Output(BaseModel):
    preferences: Preferences
    understood: list[str] = Field(default_factory=list)
    source: str = "defaults"


def kept_names(text: str, names: list[str]) -> list[str]:
    """Uslugi, ktore uzytkownik chce zachowac ("...i zostawic Spotify", "nie ruszaj Netflixa")."""
    folded = fold(text)
    kept = []
    for match in KEEP_VERBS.finditer(folded):
        clause = re.split(r"[.;!?]|\s(?:ale|lecz|a chce|i chce|oraz chce)\s", folded[match.end():], maxsplit=1)[0]
        for name in names:
            stem = fold(name).split()[0].rstrip("+")[:6]
            if stem and stem in clause and name not in kept:
                kept.append(name)
    return kept


def parse_rules(text: str, names: list[str]) -> dict:
    folded = fold(text)
    answers: dict[str, float] = {}
    found: dict = {}
    if any(w in folded for w in NO_PENALTY):
        found["avoid_penalties"] = True
        answers["penalty"] = 1.0
    elif any(w in folded for w in PENALTY_OK):
        found["avoid_penalties"] = False
        answers["penalty"] = -1.0
    if any(w in folded for w in MIN_WORDS):
        answers["aggressiveness"] = -1.0
    elif any(w in folded for w in MAX_WORDS):
        answers["aggressiveness"] = 1.0
    if wants_one_per_need(text):
        answers["duplicates"] = 1.0
    if any(w in folded for w in UNUSED_WORDS):
        answers["usage"] = 1.0
    if keep := kept_names(text, names):
        found["keep"] = keep
    if answers:
        found["answers"] = answers
    return found


def run(inp: Input) -> Output:
    base = inp.defaults or Preferences()
    rules = parse_rules(inp.text, inp.subscriptions)
    source = "rules" if rules else "defaults"
    answers = dict(base.answers)
    answers.update(rules.get("answers", {}))
    keep = [*base.keep, *rules.get("keep", [])]
    avoid = rules.get("avoid_penalties")

    if inp.text.strip():
        result = ParsePreferences().run(PrefsInput(text=inp.text, subscriptions=inp.subscriptions))
        if result.source == "llm" and result.value is not None:
            llm = result.value
            added = False
            for key, value in (("aggressiveness", llm.aggressiveness), ("duplicates", llm.duplicates),
                               ("usage", llm.usage)):
                if value is not None and key not in rules.get("answers", {}):
                    answers[key] = float(value)
                    added = True
            if avoid is None and llm.avoid_penalties is not None:
                avoid = llm.avoid_penalties
                answers.setdefault("penalty", 1.0 if avoid else -1.0)
                added = True
            for name in llm.keep:
                if (matched := match_name(name, inp.subscriptions)) and matched not in keep:
                    keep.append(matched)
                    added = True
            if added:
                source = "rules+llm" if source == "rules" else "llm"

    prefs = base.model_copy(update={
        "answers": answers, "keep": list(dict.fromkeys(keep)), "raw_text": inp.text,
        "avoid_penalties": base.avoid_penalties if avoid is None else avoid,
        "dedupe": 1.0 if answers.get("duplicates", 0) > 0 else base.dedupe,
    })
    understood = set(answers) | ({"keep"} if prefs.keep else set())
    understood |= {"avoid_penalties"} if avoid is not None else set()
    return Output(preferences=prefs, understood=sorted(understood), source=source)
