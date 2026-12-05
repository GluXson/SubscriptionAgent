"""Poprawki uzytkownika do zestawienia.

Z modelem: model rozumie cala wiadomosc (takze kilka zmian naraz), a reguly ja uzupelniaja -
zmiana znaleziona przez reguly, ktorej model nie zwrocil, jest dodawana. Bez modelu: same reguly.
Model nie moze podac kwoty ani okresu, ktorych nie ma w wiadomosci (walidacja w ParseCorrections).
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from core.catalog import find_by_name, plan_period
from core.models import Period, Subscription
from core.textutil import find_amounts, fold, match_name
from llm.tasks.parse_corrections import CorrectionsInput, ParseCorrections

NAME = "apply_corrections"
LABEL = "Wprowadzanie poprawek"
CRITICAL = True

REMOVE_RE = re.compile(r"^(?:usun|wykresl|skasuj|nie mam|nie place za|nie placisz za|bez)\s+(?P<name>.+)$")
ADD_RE = re.compile(r"^(?:dodaj|mam tez|mam jeszcze|place tez za)\s+(?P<rest>.+)$")


class Change(BaseModel):
    action: Literal["update", "remove", "add"]
    name: str
    price: Decimal | None = None
    period: Period | None = None
    plan: str | None = None


class Input(BaseModel):
    subscriptions: list[Subscription]
    text: str


class Output(BaseModel):
    subscriptions: list[Subscription]
    changes: list[Change] = Field(default_factory=list)
    understood: bool = False
    source: Literal["rules", "llm", "none"] = "none"
    warnings: list[str] = Field(default_factory=list)


def _period(clause: str) -> Period | None:
    if re.search(r"(rocz|/rok|na rok|za rok|\brok\b)", clause):
        return "yearly"
    if re.search(r"(miesi|/mies)", clause):
        return "monthly"
    return None


def parse_rules(text: str, names: list[str]) -> list[Change]:
    changes: list[Change] = []
    for raw in re.split(r"[;\n]+|[.,](?=\s|$)|\s+(?:oraz|a także|a takze)\s+", text):
        clause = fold(raw).strip()
        if not clause:
            continue

        if match := REMOVE_RE.match(clause):
            name = match_name(match.group("name"), names)
            if name:
                changes.append(Change(action="remove", name=name))
            continue

        amounts = find_amounts(raw)
        if match := ADD_RE.match(clause):
            rest = match.group("rest")
            if amounts:
                label = re.split(r"\s+(?:za\s+)?\d", rest, maxsplit=1)[0].strip()
                if label and not match_name(label, names):
                    service = find_by_name(label)
                    changes.append(Change(
                        action="add", name=service.name if service else label.title(),
                        price=amounts[0][0], period=_period(clause) or "monthly",
                    ))
            continue

        mentioned = [n for n in names if fold(n) in clause]
        if len(mentioned) == 1 and amounts:
            changes.append(Change(action="update", name=mentioned[0], price=amounts[0][0], period=_period(clause)))
        elif len(mentioned) == 1 and _period(clause):
            changes.append(Change(action="update", name=mentioned[0], period=_period(clause)))
    return changes


def apply(subscriptions: list[Subscription], changes: list[Change]) -> list[Subscription]:
    result = [s.model_copy(deep=True) for s in subscriptions]
    for change in changes:
        names = [s.name for s in result]
        target = match_name(change.name, names)
        if change.action == "remove" and target:
            result = [s for s in result if s.name != target]
        elif change.action == "update" and target:
            sub = next(s for s in result if s.name == target)
            if change.price is not None:
                sub.price = change.price
            if change.plan:
                sub.plan = change.plan
            period = change.period or plan_period(change.plan, sub.service_id)
            if period is not None:
                sub.period = period
            sub.source, sub.confidence = "user", 1.0
        elif change.action == "add" and change.price is not None and not target:
            service = find_by_name(change.name)
            result.append(Subscription(
                name=change.name, price=change.price,
                period=change.period or plan_period(change.plan, service.id if service else None) or "monthly",
                plan=change.plan,
                contract=service.contract if service else "unknown",
                service_id=service.id if service else None, source="user",
            ))
    return result


def merge(primary: list[Change], extra: list[Change]) -> list[Change]:
    """Zmiany modelu + brakujace z regul; puste pola zmiany modelu uzupelnia ta sama zmiana z regul."""
    result = [c.model_copy() for c in primary]
    for change in extra:
        same = next((c for c in result if c.action == change.action and fold(c.name) == fold(change.name)), None)
        if same is None:
            result.append(change)
            continue
        for field in ("price", "period", "plan"):
            if getattr(same, field) is None and getattr(change, field) is not None:
                setattr(same, field, getattr(change, field))
    return result


def run(inp: Input) -> Output:
    names = [s.name for s in inp.subscriptions]
    rules = parse_rules(inp.text, names)
    changes, source = rules, ("rules" if rules else "none")

    result = ParseCorrections().run(CorrectionsInput(
        text=inp.text,
        subscriptions=[{"name": s.name, "price": float(s.price) if s.price is not None else None,
                        "period": s.period, "plan": s.plan}
                       for s in inp.subscriptions],
    ))
    if result.source == "llm" and result.value is not None:
        llm = [Change(action=c.action, name=match_name(c.name, names) or c.name if c.action != "add" else c.name,
                      price=Decimal(str(c.price)) if c.price is not None else None,
                      period=c.period, plan=c.plan) for c in result.value.changes]
        changes = merge(llm, rules)
        source = "llm" if llm else source

    out = Output(subscriptions=apply(inp.subscriptions, changes), changes=changes,
                 understood=bool(changes), source=source)
    if not changes:
        out.warnings.append("Nie zrozumiałem poprawki. Napisz np. „Netflix kosztuje 33 zł” albo „usuń Disney+”.")
    return out
