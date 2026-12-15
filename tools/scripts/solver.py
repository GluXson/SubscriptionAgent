"""Decision: what to remove, what to keep - always two variants, deterministic (no model).

1. Services that overlap (groups from the model, e.g. Netflix / HBO Max / Disney+): the best one of the group
   stays - the one marked "Keep", otherwise the one with the highest keep score (value for money,
   then usage). The rest of the group are cancellation candidates.
2. Other services are scored individually: keep score below the threshold -> cancel.
3. "Balanced" variant: threshold from the preferences ("how boldly to cut" slider); overlapping ones are removed
   when the "overlapping" slider is not set to "not necessarily".
   "Thriftier" variant: threshold higher by 0.15 and always without overlaps; if it would come out the same,
   the next weakest service is added.
Protected services (Keep, penalty with "no penalties", no amount) are never cancelled.
Missing usage data does not cause cancellation - the score is then computed from value for money.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel

from core.models import Decision, OverlapGroup, Preferences, ScoredSubscription, Selection, Strategy, money
from tools.scripts.scoring import pln_monthly
from tools.scripts.service_overlaps import Group, find

NAME = "solver"
LABEL = "Choice: what to remove, what to keep"
CRITICAL = True

TITLES: dict[Strategy, str] = {"balanced": "Balanced", "thrifty": "Thriftier"}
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
            return f"used {usage.active_days_90} days in the last 90"
        if usage.days_since_last_use is not None:
            return f"last used {usage.days_since_last_use} days ago"
    return ""


def _facts(item: ScoredSubscription) -> str:
    bits = []
    if item.value is not None:
        bits.append(f"value for money {item.value}/5")
    if text := _usage_text(item):
        bits.append(text)
    return ", ".join(bits)


def _winners(items: dict[str, ScoredSubscription], groups: list[Group]) -> tuple[dict, dict, list[OverlapGroup]]:
    """winner_of[name] = (winner, need, members) for the losers; wins[name] = (need, others)."""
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
                                      reason=f"{name} gives the most for its price",
                                      stats={m.subscription.name: _facts(m) for m in members}))
    return lost, wins, described


def _keep_reason(item: ScoredSubscription, wins: dict, threshold: float) -> str:
    name = item.subscription.name
    if not item.eligible and item.reasons:
        return item.reasons[0]
    if name in wins:
        need, others = wins[name]
        return f"Best of the services for: {need} (instead of {', '.join(others)})" + (f" – {_facts(item)}" if _facts(item) else "")
    if not item.components.get("known_value") and not item.components.get("known_usage"):
        return "No data that would argue for cancelling."
    facts = _facts(item)
    if item.keep_score < threshold + STEP:
        return "Borderline - stays in this variant" + (f": {facts}." if facts else ".")
    if item.value_reason and item.value is not None and item.value >= 3:
        return item.value_reason
    return "Worth keeping" + (f": {facts}." if facts else ".")


def _cancel_reason(item: ScoredSubscription, lost: dict, filler: set[str]) -> str:
    name = item.subscription.name
    if name in lost:
        winner, need = lost[name]
        return f"Overlaps with {winner} ({need}) - {winner} gives more for its price."
    facts = _facts(item)
    if name in filler:
        return "Least needed of the rest - dropped in the thriftier variant" + (f" ({facts})." if facts else ".")
    if item.components.get("known_usage") and item.components["usage"] < 0.3:
        return "Rarely used" + (f": {facts}." if facts else ".")
    if item.value is not None and item.value <= 2:
        return item.value_reason or f"Little for its price: value for money {item.value}/5."
    return "Weaker score than the other services" + (f": {facts}." if facts else ".")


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
        extra.append("The savings include amounts in other currencies converted approximately.")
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
        notes.append("Without the language model I don't judge the value of services or which ones overlap - "
                     "the decision is based on usage and price.")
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
        thrifty_notes.append("There is nothing left that could sensibly be cancelled - both variants are the same.")

    return Output(selections=[
        _selection("balanced", balanced, items, lost, wins, described, notes, threshold),
        _selection("thrifty", thrifty, items, lost, wins, described, thrifty_notes, threshold + STEP, filler),
    ])
