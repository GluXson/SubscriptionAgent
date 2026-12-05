"""Suwaki zawsze po celu: model wybiera 1-5 wskaznikow z katalogu (choose_indicators), Python pilnuje sensu.

Wskaznik trafia na liste dostepnych tylko wtedy, gdy ma znaczenie dla danych uzytkownika: bez danych
o uzywaniu nie pytamy o uzywanie, bez dublujacych sie uslug - o dublowanie, bez umow z kara - o kary.
Bez modelu albo po nieudanej walidacji wybor robia reguly (kolejnosc PRIORITY). Ustawienie poczatkowe
suwaka: z celu (parse_preferences) albo od modelu.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from core.fuzzy import ANSWER_LEVELS
from core.models import Preferences, Subscription
from llm.tasks.choose_indicators import ChooseIndicators, IndicatorsInput

NAME = "preference_questions"
LABEL = "Dobór wskaźników (suwaki)"
CRITICAL = True
USES_LLM = True

INDICATORS = {
    "value": ("Czy decydować przede wszystkim po tym, ile usługa daje za swoją cenę?",
              "Wysoko: liczy się wartość do ceny bardziej niż to, jak często z niej korzystasz."),
    "duplicates": ("Czy pozbyć się usług, które się dublują?",
                   "Wysoko: z usług do tego samego (np. seriali) zostaje tylko najlepsza."),
    "usage": ("Czy rezygnować z usług, z których mało korzystasz?",
              "Wysoko: rzadko używane usługi szybciej trafią do rezygnacji."),
    "aggressiveness": ("Jak śmiało ciąć?",
                       "Wysoko: więcej usług trafi do rezygnacji; nisko: tylko to, co oczywiste."),
    "penalty": ("Czy unikać rezygnacji, za które grozi kara lub utrata opłaconego okresu?",
                "Wysoko: umowy z karą zostają."),
    "price": ("Czy najdroższe usługi mają być pierwsze do przeglądu?",
              "Wysoko: cena waży więcej przy decyzji."),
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
        "duplicates": (bool(overlaps.groups), "żadne usługi się nie dublują"),
        "usage": (bool(with_usage), "brak danych o używaniu"),
        "aggressiveness": (True, ""),
        "penalty": (bool(commitments), "brak umów z zobowiązaniem"),
        "price": (len(priced) >= 2, "za mało usług z kwotą"),
    }
    ok = {k: INDICATORS[k][0] for k in PRIORITY if checks[k][0]}
    skipped = {k: checks[k][1] for k in PRIORITY if not checks[k][0]}
    data = {
        "uslugi": len(subs),
        "dane_o_uzywaniu": f"{len(with_usage)} z {len(subs)}",
        "dubluja_sie": [f"{g.need}: {', '.join(g.members)}" for g in overlaps.groups],
        "umowy_z_zobowiazaniem": commitments,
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
