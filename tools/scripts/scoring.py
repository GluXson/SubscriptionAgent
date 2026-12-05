"""Wynik zachowania subskrypcji (0..1, im wyzszy, tym bardziej warto zostawic) i reguly ochrony.

Skladowe (wagi z preferencji / suwakow):
- wartosc do ceny (glowna): ocena modelu 1-5 (service_overlaps) - co usluga daje za swoja cene,
- uzywanie (drugorzedne): dni z wizytami w 90 dniach, lagodnie - czas od ostatniego uzycia,
- cena: tansze uslugi lekko zyskuja.
Brakujacy skladnik (brak modelu albo historii) nie jest liczony - wagi pozostalych sie przeskalowuja.
Gdy brak i wartosci, i uzywania, wynik jest neutralny (0,5) - brak danych nie spycha uslugi do rezygnacji.
Uslugi chronione: "Zostaw subskrypcje", kara przy "bez kar", brak kwoty.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel

from core.models import Preferences, ScoredSubscription, Subscription, Terms
from core.textutil import fold

NAME = "scoring"
LABEL = "Wartościowanie subskrypcji"
CRITICAL = True

ACTIVE_DAYS_FULL = 15
NEUTRAL = 0.5
RATES = {"PLN": Decimal(1), "EUR": Decimal("4.3"), "USD": Decimal("4.0"), "GBP": Decimal("5.0")}


class Input(BaseModel):
    subscriptions: list[Subscription]
    preferences: Preferences
    terms: list[Terms] | None = None
    assess: bool = True


class Output(BaseModel):
    items: list[ScoredSubscription]
    assessed: bool = False


def pln_monthly(sub: Subscription) -> Decimal | None:
    """Cena miesieczna w zlotych (inne waluty przeliczone orientacyjnie)."""
    price = sub.monthly_price
    if price is None:
        return None
    return (price * RATES.get(sub.currency, Decimal(1))).quantize(Decimal("0.01"))


def usage_component(sub: Subscription) -> float | None:
    usage = sub.usage
    if usage is None:
        return None
    active, days = usage.active_days_90, usage.days_since_last_use
    if active is None and days is None:
        return None
    recency = 1 - min(days / 90, 1.0) if days is not None else NEUTRAL
    activity = min(active / ACTIVE_DAYS_FULL, 1.0) if active is not None else recency
    return round(0.75 * activity + 0.25 * recency, 3)


def components(sub: Subscription, value: int | None, max_price: Decimal) -> dict[str, float]:
    price = pln_monthly(sub)
    usage = usage_component(sub)
    return {
        "value": round((value - 1) / 4, 3) if value is not None else NEUTRAL,
        "usage": usage if usage is not None else NEUTRAL,
        "price": round(1 - float(price / max_price), 3) if price is not None and max_price else NEUTRAL,
        "known_value": 1.0 if value is not None else 0.0,
        "known_usage": 1.0 if usage is not None else 0.0,
    }


def keep_score(parts: dict[str, float], prefs: Preferences) -> float:
    if not parts["known_value"] and not parts["known_usage"]:
        return NEUTRAL
    w = prefs.weights
    weights = {"value": w.value * parts["known_value"], "usage": w.usage * parts["known_usage"], "price": w.price}
    total = sum(weights.values()) or 1.0
    score = sum(weights[k] * parts[k] for k in weights) / total
    return round(min(max(score, 0.0), 1.0), 3)


def _rules(sub: Subscription, prefs: Preferences, terms: Terms | None) -> tuple[bool, list[str], list[str]]:
    reasons, warnings = [], []
    if sub.keep or fold(sub.name) in {fold(k) for k in prefs.keep}:
        reasons.append("Zaznaczona jako „Zostaw subskrypcję”.")
    if sub.price is None:
        reasons.append("Brak kwoty – uzupełnij ją, żeby ocenić tę usługę.")
    penalty = sub.contract == "annual_with_penalty" or bool(terms and terms.has_penalty)
    if prefs.avoid_penalties and penalty:
        reasons.append("Wcześniejsza rezygnacja grozi karą, a chcesz jej uniknąć.")
    elif penalty:
        warnings.append("Możliwa kara za wcześniejsze zakończenie.")
    if terms is not None and terms.notice_days:
        warnings.append(f"Okres wypowiedzenia: {terms.notice_days} dni.")
    if sub.currency != "PLN" and sub.price is not None:
        warnings.append(f"Cena w {sub.currency} – do porównania przeliczona orientacyjnie.")
    if usage_component(sub) is None:
        warnings.append("Brak danych o używaniu – decyduje wartość do ceny.")
    return not reasons, reasons, warnings


def run(inp: Input) -> Output:
    prefs = inp.preferences
    terms_by_name = {t.subscription: t for t in inp.terms or []}
    prices = [p for s in inp.subscriptions if (p := pln_monthly(s)) is not None]
    max_price = max(prices, default=Decimal(0))

    assessment = None
    if inp.assess:
        from tools.scripts.service_overlaps import find

        assessment = find(inp.subscriptions)
    values = assessment.value if assessment else {}

    items = []
    for sub in inp.subscriptions:
        terms = terms_by_name.get(sub.name)
        value = values.get(sub.name)
        parts = components(sub, value, max_price)
        eligible, reasons, warnings = _rules(sub, prefs, terms)
        items.append(ScoredSubscription(
            subscription=sub, keep_score=keep_score(parts, prefs), components=parts,
            eligible=eligible, reasons=reasons, warnings=warnings, terms=terms, value=value,
            value_reason=assessment.value_reason.get(sub.name, "") if assessment else "",
            does=assessment.does.get(sub.name, "") if assessment else "",
        ))
    items.sort(key=lambda i: i.keep_score)
    return Output(items=items, assessed=bool(assessment and assessment.source == "llm"))
