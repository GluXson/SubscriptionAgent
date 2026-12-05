"""Ocena subskrypcji przez model: co daje kazda, ile daje za swoja cene (1-5) i ktore sie dubluja.

Model zna uslugi. Python sprawdza tylko spojnosc (kazda nazwa z listy, kazda usluga w co najwyzej
jednej grupie, ocena 1-5). Bez modelu nie ma grup ani ocen - decyzja opiera sie wtedy na uzywaniu i cenie.
Wynik jest zapamietywany dla tej samej listy (wywoluja go goal_suggestions, preference_questions i scoring).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from core.models import Subscription
from llm.client import get_client
from llm.tasks.group_services import GroupInput, GroupServices, ServiceRef

NAME = "service_overlaps"
LABEL = "Ocena, które usługi się dublują"
CRITICAL = False
USES_LLM = True


class Group(BaseModel):
    need: str
    members: list[str]


class Input(BaseModel):
    subscriptions: list[Subscription]


class Output(BaseModel):
    groups: list[Group] = Field(default_factory=list)
    does: dict[str, str] = Field(default_factory=dict)
    value: dict[str, int] = Field(default_factory=dict)
    value_reason: dict[str, str] = Field(default_factory=dict)
    source: Literal["llm", "none"] = "none"


_memory: dict[tuple, Output] = {}


def _ref(sub: Subscription) -> ServiceRef:
    price = sub.monthly_price
    return ServiceRef(name=sub.name, site=sub.site or "", plan=sub.plan or "",
                      monthly_price=f"{price}" if price is not None and sub.currency == "PLN" else "")


def _key(subs: list[Subscription]) -> tuple:
    client = get_client()
    return (id(client), *sorted(tuple(_ref(s).model_dump().values()) for s in subs))


def find(subs: list[Subscription]) -> Output:
    named = list({s.name: s for s in subs if s.name.strip()}.values())
    if not named:
        return Output()
    key = _key(named)
    if key in _memory:
        return _memory[key]
    result = GroupServices().run(GroupInput(services=[_ref(s) for s in named]))
    if result.value is None or result.source != "llm":
        return Output()
    services = result.value.services
    out = Output(groups=[Group(need=g.need.strip(), members=g.members) for g in result.value.groups],
                 does={s.name: s.does for s in services if s.known},
                 value={s.name: s.value for s in services},
                 value_reason={s.name: s.value_reason.strip() for s in services}, source="llm")
    _memory[key] = out
    return out


def forget() -> None:
    _memory.clear()


def run(inp: Input) -> Output:
    return find(inp.subscriptions)
