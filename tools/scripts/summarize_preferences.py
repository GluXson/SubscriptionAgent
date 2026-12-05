"""Podsumowanie ustawien dla uzytkownika (zamiast listy z mnoznikami).

Model pisze 2-4 zdania z faktow (zadanie summarize_preferences, walidowane). Bez modelu
albo po nieudanej walidacji - opis z szablonu, tez bez wartosci technicznych i bez kwot.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from core.fuzzy import ANSWER_LEVELS, CUT
from core.models import Preferences
from llm.tasks.summarize_preferences import SummarizePreferences, SummaryInput

NAME = "summarize_preferences"
LABEL = "Podsumowanie ustawień"
CRITICAL = False
USES_LLM = True

TOPICS = {"value": "wartość do ceny", "duplicates": "usługi, które się dublują", "usage": "rzadko używane usługi",
          "aggressiveness": "śmiałe cięcie", "price": "cena", "penalty": "unikanie kar"}
BOLDNESS = {"ostrożnie": "ostrożnie – tylko to, co oczywiste", "dość ostrożnie": "dość ostrożnie",
            "umiarkowanie": "z umiarem", "dość śmiało": "dość śmiało", "śmiało": "śmiało"}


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
        "glowne_kryterium": "ile usługa daje za swoją cenę, potem to, jak często jej używasz",
        "jak_ciac": _boldness(prefs),
        "dublujace_sie": "zostaje najlepsza z nich" if prefs.dedupe > -0.75 else "zostają, chyba że w śmielszym wariancie",
        "zostaw": list(prefs.keep),
        "kary": "unikać kar za wcześniejszą rezygnację" if prefs.avoid_penalties else "kary są dopuszczalne",
        "odpowiedzi": {TOPICS[k]: _answer_word(v) for k, v in prefs.answers.items() if k in TOPICS},
        "warianty": "zawsze dwa: zrównoważony i oszczędniejszy",
    }


def template_summary(prefs: Preferences) -> str:
    parts = [f"Ocenię każdą usługę przede wszystkim po tym, ile daje za swoją cenę, a potem po tym, jak często "
             f"z niej korzystasz. Tnę {_boldness(prefs)}."]
    if prefs.dedupe > -0.75:
        parts.append("Z usług, które się dublują (np. kilka serwisów z serialami), zostawię najlepszą.")
    topics = {k: v for k, v in prefs.answers.items() if k in TOPICS and k not in ("penalty", "aggressiveness")}
    important = [TOPICS[k] for k, v in topics.items() if v >= 0.5]
    minor = [TOPICS[k] for k, v in topics.items() if v <= -0.5]
    if important:
        parts.append("Szczególnie zwracam uwagę na: " + ", ".join(important) + ".")
    if minor:
        parts.append("Mniejsze znaczenie ma dla Ciebie: " + ", ".join(minor) + ".")
    if prefs.keep:
        parts.append("Nie ruszam: " + ", ".join(prefs.keep) + ".")
    parts.append("Omijam usługi z karą za wcześniejszą rezygnację." if prefs.avoid_penalties
                 else "Kara za wcześniejszą rezygnację nie wyklucza usługi.")
    parts.append("Pokażę dwa warianty: zrównoważony i oszczędniejszy.")
    return " ".join(parts)


def run(inp: Input) -> Output:
    facts = facts_for(inp.preferences)
    result = SummarizePreferences().run(SummaryInput(facts=facts))
    if result.source == "llm" and result.value:
        return Output(text=result.value, source="llm")
    return Output(text=template_summary(inp.preferences), source="template")
