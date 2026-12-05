"""Zadanie LLM: ocena subskrypcji - co daje kazda, ile daje za swoja cene (1-5) i ktore sie dubluja.

Jedno zapytanie dla calej listy. Python sprawdza spojnosc: kazda nazwa raz, grupy tylko z nazw
z listy, usluga w co najwyzej jednej grupie, ocena 1-5 z krotkim powodem bez liczb spoza danych.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from core.textutil import numbers_in
from llm.task import LLMTask


class ServiceRef(BaseModel):
    name: str
    site: str = ""
    plan: str = ""
    monthly_price: str = ""


class GroupInput(BaseModel):
    services: list[ServiceRef]


class Described(BaseModel):
    name: str
    does: str
    known: bool
    value: int = Field(ge=1, le=5)
    value_reason: str


class NeedGroup(BaseModel):
    need: str
    members: list[str] = Field(min_length=2)


class GroupOutput(BaseModel):
    services: list[Described]
    groups: list[NeedGroup]


class GroupServices(LLMTask[GroupInput, GroupOutput]):
    name = "group_services"
    prompt = "group_services"
    output_model = GroupOutput
    max_tokens = 1800
    max_attempts = 3

    def validate(self, inp: GroupInput, out: GroupOutput) -> list[str]:
        problems = []
        expected = [s.name for s in inp.services]
        got = [s.name for s in out.services]
        if sorted(got) != sorted(expected):
            missing = sorted(set(expected) - set(got))
            extra = sorted(set(got) - set(expected))
            problems.append(f"services ma zawierac kazda usluge dokladnie raz. Brakuje: {missing}, nadmiarowe: {extra}.")
        unknown = {s.name for s in out.services if not s.known}
        allowed = numbers_in(inp.model_dump_json())
        for item in out.services:
            if not item.does.strip() or len(item.does) > 60 or re.search(r"https?://|[{}<>]", item.does):
                problems.append(f"{item.name}: does to 2-6 slow po polsku.")
            if not item.value_reason.strip() or len(item.value_reason) > 120:
                problems.append(f"{item.name}: value_reason to jedno krotkie zdanie (do 120 znakow).")
            extra = numbers_in(item.value_reason) - allowed
            if extra:
                problems.append(f"{item.name}: value_reason zawiera liczby spoza danych ({sorted(map(str, extra))}).")
        placed: set[str] = set()
        for group in out.groups:
            if not group.need.strip() or len(group.need) > 40:
                problems.append("need to 1-4 slowa.")
            if len(set(group.members)) != len(group.members):
                problems.append(f"Grupa '{group.need}' powtarza usluge.")
            for member in group.members:
                if member not in expected:
                    problems.append(f"'{member}' nie ma na wejsciu - uzywaj dokladnie podanych nazw.")
                elif member in placed:
                    problems.append(f"'{member}' jest w dwoch grupach - kazda usluga w co najwyzej jednej.")
                elif member in unknown:
                    problems.append(f"'{member}' ma known=false, wiec nie moze byc w grupie.")
                placed.add(member)
        return problems
