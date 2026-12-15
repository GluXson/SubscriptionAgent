"""User corrections to the summary.

With the model: the model understands the whole message (also several changes at once), and rules complement it -
a change found by the rules that the model did not return is added. Without the model: rules only.
The model may not give an amount or period that is not in the message (validation in ParseCorrections).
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
LABEL = "Applying corrections"
CRITICAL = True

REMOVE_RE = re.compile(r"^(?:remove|delete|drop|cancel|i don't have|i dont have|i no longer pay for|no more|without)\s+(?P<name>.+)$")
ADD_RE = re.compile(r"^(?:add|i also have|i also pay for|also)\s+(?P<rest>.+)$")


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
    if re.search(r"(yearly|annual|per year|a year|/\s*y(ea)?r\b|\byear\b)", clause):
        return "yearly"
    if re.search(r"(monthly|per month|a month|/\s*mo(nth)?\b|\bmonth\b)", clause):
        return "monthly"
    return None


def parse_rules(text: str, names: list[str]) -> list[Change]:
    changes: list[Change] = []
    for raw in re.split(r"[;\n]+|[.,](?=\s|$)|\s+(?:and|as well as|plus)\s+", text):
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
                label = re.split(r"\s+(?:for\s+|at\s+)?\d", rest, maxsplit=1)[0].strip()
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
    """Model changes + missing ones from the rules; empty fields of a model change are filled from the same rule change."""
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
        out.warnings.append("I didn't understand the correction. Write e.g. \"Netflix costs 33 PLN\" or \"remove Disney+\".")
    return out
