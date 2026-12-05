"""Decyzja: co usunac, co zostawic - zawsze dwa warianty, deterministycznie (bez modelu).

1. Uslugi, ktore sie dubluja (grupy od modelu, np. Netflix / HBO Max / Disney+): zostaje najlepsza
   z grupy - oznaczona "Zostaw", a inaczej ta z najwyzszym wynikiem zachowania (wartosc do ceny,
   potem uzywanie). Reszta grupy to kandydaci do rezygnacji.
2. Pozostale uslugi oceniane osobno: wynik zachowania ponizej progu -> rezygnacja.
3. Wariant "Zrownowazony": prog z preferencji (suwak "jak smialo ciac"); dublujace sie usuwane,
   gdy suwak "dublujace sie" nie jest na "niekoniecznie".
   Wariant "Oszczedniejszy": prog wyzszy o 0,15 i zawsze bez dublujacych sie; gdy wyszedlby taki sam,
   dochodzi nastepna najslabsza usluga.
Uslugi chronione (Zostaw, kara przy "bez kar", brak kwoty) nigdy nie trafiaja do rezygnacji.
Brak danych o uzywaniu nie powoduje rezygnacji - wynik jest wtedy liczony z wartosci do ceny.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel

from core.models import Decision, OverlapGroup, Preferences, ScoredSubscription, Selection, Strategy, money
from tools.scripts.scoring import pln_monthly
from tools.scripts.service_overlaps import Group, find

NAME = "solver"
LABEL = "Wybór: co usunąć, co zostawić"
CRITICAL = True

TITLES: dict[Strategy, str] = {"balanced": "Zrównoważony", "thrifty": "Oszczędniejszy"}
STEP = 0.15


class Input(BaseModel):
    items: list[ScoredSubscription]
    preferences: Preferences
    groups: list[Group] | None = None


class Output(BaseModel):
    selections: list[Selection]


def _usage_text(item: ScoredSubscription) -> str:
    usage = item.subscription.usage
    if item.components.get("known_usage") and usage is not None:
        if usage.active_days_90 is not None:
            return f"używana {usage.active_days_90} dni w ostatnich 90"
        if usage.days_since_last_use is not None:
            return f"ostatnio używana {usage.days_since_last_use} dni temu"
    return ""


def _facts(item: ScoredSubscription) -> str:
    bits = []
    if item.value is not None:
        bits.append(f"wartość do ceny {item.value}/5")
    if text := _usage_text(item):
        bits.append(text)
    return ", ".join(bits)


def _winners(items: dict[str, ScoredSubscription], groups: list[Group]) -> tuple[dict, dict, list[OverlapGroup]]:
    """winner_of[nazwa] = (zwyciezca, potrzeba, czlonkowie) dla przegranych; wins[nazwa] = (potrzeba, inni)."""
    lost: dict[str, tuple[str, str]] = {}
    wins: dict[str, tuple[str, list[str]]] = {}
    described: list[OverlapGroup] = []
    placed: set[str] = set()
    for group in groups:
        members = [items[m] for m in dict.fromkeys(group.members) if m in items and m not in placed]
        if len(members) < 2:
            continue
        placed.update(m.subscription.name for m in members)
        protected_keep = [m for m in members if not m.eligible and m.subscription.keep]
        best = max(protected_keep or members, key=lambda m: (m.keep_score, -float(pln_monthly(m.subscription) or 0)))
        name = best.subscription.name
        others = [m.subscription.name for m in members if m is not best]
        wins[name] = (group.need, others)
        for other in others:
            lost[other] = (name, group.need)
        described.append(OverlapGroup(need=group.need, kept=[name], cancelled=others,
                                      reason=f"{name} daje najwięcej za swoją cenę",
                                      stats={m.subscription.name: _facts(m) for m in members}))
    return lost, wins, described


def _keep_reason(item: ScoredSubscription, wins: dict, threshold: float) -> str:
    name = item.subscription.name
    if not item.eligible and item.reasons:
        return item.reasons[0]
    if name in wins:
        need, others = wins[name]
        return f"Najlepsza z usług do: {need} (zamiast {', '.join(others)})" + (f" – {_facts(item)}" if _facts(item) else "")
    if not item.components.get("known_value") and not item.components.get("known_usage"):
        return "Brak danych, które przemawiałyby za rezygnacją."
    facts = _facts(item)
    if item.keep_score < threshold + STEP:
        return "Na granicy – w tym wariancie zostaje" + (f": {facts}." if facts else ".")
    if item.value_reason and item.value is not None and item.value >= 3:
        return item.value_reason
    return "Warto zostawić" + (f": {facts}." if facts else ".")


def _cancel_reason(item: ScoredSubscription, lost: dict, filler: set[str]) -> str:
    name = item.subscription.name
    if name in lost:
        winner, need = lost[name]
        return f"Dubluje się z {winner} ({need}) – {winner} daje więcej za swoją cenę."
    facts = _facts(item)
    if name in filler:
        return "Najmniej potrzebna z pozostałych – w oszczędniejszym wariancie odpada" + (f" ({facts})." if facts else ".")
    if item.components.get("known_usage") and item.components["usage"] < 0.3:
        return "Mało używana" + (f": {facts}." if facts else ".")
    if item.value is not None and item.value <= 2:
        return item.value_reason or f"Mało za swoją cenę: wartość do ceny {item.value}/5."
    return "Słabszy wynik niż pozostałe usługi" + (f": {facts}." if facts else ".")


def _selection(strategy: Strategy, cancel: set[str], items: list[ScoredSubscription], lost: dict, wins: dict,
               groups: list[OverlapGroup], notes: list[str], threshold: float, filler: set[str] = frozenset()) -> Selection:
    chosen = [i for i in items if i.subscription.name in cancel]
    kept = [i for i in items if i.subscription.name not in cancel]
    savings = money(sum((pln_monthly(i.subscription) or Decimal(0) for i in chosen), Decimal(0)))
    decisions = [Decision(name=i.subscription.name, action="cancel", reason=_cancel_reason(i, lost, set(filler)),
                          monthly_price=i.subscription.monthly_price)
                 for i in sorted(chosen, key=lambda i: i.keep_score)]
    decisions += [Decision(name=i.subscription.name, action="keep", reason=_keep_reason(i, wins, threshold),
                           monthly_price=i.subscription.monthly_price)
                  for i in sorted(kept, key=lambda i: -i.keep_score)]
    extra = list(notes)
    if any(i.subscription.currency != "PLN" for i in chosen):
        extra.append("Oszczędność obejmuje kwoty w innych walutach przeliczone orientacyjnie.")
    return Selection(
        strategy=strategy, title=TITLES[strategy],
        cancel=[d.name for d in decisions if d.action == "cancel"],
        keep=[d.name for d in decisions if d.action == "keep"],
        monthly_savings=savings, yearly_savings=money(savings * 12),
        decisions=decisions, notes=extra, groups=groups,
    )


def run(inp: Input) -> Output:
    prefs = inp.preferences
    items = list(inp.items)
    by_name = {i.subscription.name: i for i in items}
    if inp.groups is not None:
        groups, assessed = inp.groups, True
    else:
        overlaps = find([i.subscription for i in items])
        groups, assessed = overlaps.groups, overlaps.source == "llm"
    lost, wins, described = _winners(by_name, groups)

    notes = []
    if not assessed:
        notes.append("Bez modelu językowego nie oceniam wartości usług ani tego, które się dublują – "
                     "decyzja opiera się na używaniu i cenie.")
    eligible = [i for i in items if i.eligible]
    losers = {i.subscription.name for i in eligible if i.subscription.name in lost}
    singles = [i for i in eligible if i.subscription.name not in wins and i.subscription.name not in lost]

    threshold = prefs.cut_threshold
    balanced = {i.subscription.name for i in singles if i.keep_score < threshold}
    if prefs.dedupe > -0.75:
        balanced |= losers
    thrifty = balanced | losers | {i.subscription.name for i in singles if i.keep_score < threshold + STEP}

    filler: set[str] = set()
    if thrifty == balanced:
        rest = sorted((i for i in eligible if i.subscription.name not in thrifty and i.subscription.name not in wins),
                      key=lambda i: i.keep_score)
        if rest:
            filler = {rest[0].subscription.name}
            thrifty = thrifty | filler
    thrifty_notes = list(notes)
    if thrifty == balanced:
        thrifty_notes.append("Nie ma już nic, z czego można by rozsądnie zrezygnować – oba warianty są takie same.")

    return Output(selections=[
        _selection("balanced", balanced, items, lost, wins, described, notes, threshold),
        _selection("thrifty", thrifty, items, lost, wins, described, thrifty_notes, threshold + STEP, filler),
    ])
