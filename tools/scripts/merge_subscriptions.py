"""Merging new items into the list: the same service (catalog or name) is not duplicated.

Example: Netflix from history (no amount) + Netflix from an invoice (49.99 PLN) -> one item with the amount
from the invoice and the last-use date from the history.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from core.models import Subscription
from core.textutil import fold

NAME = "merge_subscriptions"
LABEL = "Merging the subscription list"
CRITICAL = True


class Input(BaseModel):
    current: list[Subscription]
    new: list[Subscription]


class Output(BaseModel):
    subscriptions: list[Subscription]
    added: list[str] = Field(default_factory=list)
    merged: list[str] = Field(default_factory=list)
    changes: list[str] = Field(default_factory=list)


SYMBOLS = {"PLN": "PLN", "EUR": "€", "USD": "$", "GBP": "£"}
PERIODS = {"monthly": "month", "yearly": "year"}


def _money(sub: Subscription) -> str:
    if sub.price is None:
        return "no amount"
    amount = f"{sub.price:.2f}"
    return f"{amount} {SYMBOLS.get(sub.currency, sub.currency)} / {PERIODS.get(sub.period, sub.period)}"


def _key(sub: Subscription) -> str:
    return f"id:{sub.service_id}" if sub.service_id else f"name:{fold(sub.name).strip()}"


def run(inp: Input) -> Output:
    result = [s.model_copy(deep=True) for s in inp.current]
    index = {_key(s): s for s in result}
    added: list[str] = []
    merged: list[str] = []
    changes: list[str] = []
    for new in inp.new:
        existing = index.get(_key(new)) or index.get(f"name:{fold(new.name).strip()}")
        if existing is None:
            copy = new.model_copy(deep=True)
            result.append(copy)
            index[_key(copy)] = copy
            added.append(copy.name)
            changes.append(f"{copy.name}: new item - {_money(copy)}")
            continue
        before = _money(existing)
        was_history = existing.source == "history"
        if new.price is not None and (existing.price is None or existing.source != "user"):
            existing.price, existing.period, existing.currency = new.price, new.period, new.currency
            if existing.source == "history":
                existing.source = new.source
        after = _money(existing)
        if existing.price is not None and before == "no amount":
            changes.append(f"{existing.name}: filled in the amount {after}"
                           + (" in the item from history." if was_history else ""))
        elif before != after:
            changes.append(f"{existing.name}: {before} → {after}")
        elif new.price is not None and existing.source == "user" and new.price != existing.price:
            changes.append(f"{existing.name}: your amount {after} stays (in the file: {_money(new)}).")
        else:
            changes.append(f"{existing.name}: no changes - the same item.")
        existing.plan = existing.plan or new.plan
        existing.usage = existing.usage or new.usage
        existing.service_id = existing.service_id or new.service_id
        if existing.contract == "unknown":
            existing.contract = new.contract
        existing.keep = existing.keep or new.keep
        existing.notes = list(dict.fromkeys(existing.notes + new.notes))
        merged.append(existing.name)
    return Output(subscriptions=result, added=added, merged=merged, changes=changes)
