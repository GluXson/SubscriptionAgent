"""Laczenie nowych pozycji z lista: ta sama usluga (katalog lub nazwa) nie jest dublowana.

Przyklad: Netflix z historii (bez kwoty) + Netflix z faktury (49,99 zl) -> jedna pozycja z kwota
z faktury i data ostatniego uzycia z historii.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from core.models import Subscription
from core.textutil import fold

NAME = "merge_subscriptions"
LABEL = "Łączenie listy subskrypcji"
CRITICAL = True


class Input(BaseModel):
    current: list[Subscription]
    new: list[Subscription]


class Output(BaseModel):
    subscriptions: list[Subscription]
    added: list[str] = Field(default_factory=list)
    merged: list[str] = Field(default_factory=list)
    changes: list[str] = Field(default_factory=list)


SYMBOLS = {"PLN": "zł", "EUR": "€", "USD": "$", "GBP": "£"}
PERIODS = {"monthly": "mies.", "yearly": "rok"}


def _money(sub: Subscription) -> str:
    if sub.price is None:
        return "bez kwoty"
    amount = f"{sub.price:.2f}".replace(".", ",")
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
            changes.append(f"{copy.name}: nowa pozycja – {_money(copy)}")
            continue
        before = _money(existing)
        was_history = existing.source == "history"
        if new.price is not None and (existing.price is None or existing.source != "user"):
            existing.price, existing.period, existing.currency = new.price, new.period, new.currency
            if existing.source == "history":
                existing.source = new.source
        after = _money(existing)
        if existing.price is not None and before == "bez kwoty":
            changes.append(f"{existing.name}: uzupełniono kwotę {after}"
                           + (" w pozycji z historii." if was_history else ""))
        elif before != after:
            changes.append(f"{existing.name}: {before} → {after}")
        elif new.price is not None and existing.source == "user" and new.price != existing.price:
            changes.append(f"{existing.name}: zostaje Twoja kwota {after} (w pliku: {_money(new)}).")
        else:
            changes.append(f"{existing.name}: bez zmian – ta sama pozycja.")
        existing.plan = existing.plan or new.plan
        existing.usage = existing.usage or new.usage
        existing.service_id = existing.service_id or new.service_id
        if existing.contract == "unknown":
            existing.contract = new.contract
        existing.keep = existing.keep or new.keep
        existing.notes = list(dict.fromkeys(existing.notes + new.notes))
        merged.append(existing.name)
    return Output(subscriptions=result, added=added, merged=merged, changes=changes)
