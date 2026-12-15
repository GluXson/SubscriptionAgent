"""LLM task: subscription assessment - what each one gives, how much it gives for its price (1-5) and which ones overlap.

One request for the whole list. Python checks consistency: each name once, groups only from names
on the list, a service in at most one group, a rating 1-5 with a short reason without numbers outside the data.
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
            problems.append(f"services must contain every service exactly once. Missing: {missing}, extra: {extra}.")
        unknown = {s.name for s in out.services if not s.known}
        allowed = numbers_in(inp.model_dump_json())
        for item in out.services:
            if not item.does.strip() or len(item.does) > 60 or re.search(r"https?://|[{}<>]", item.does):
                problems.append(f"{item.name}: does must be 2-6 English words.")
            if not item.value_reason.strip() or len(item.value_reason) > 120:
                problems.append(f"{item.name}: value_reason must be one short sentence (up to 120 characters).")
            extra = numbers_in(item.value_reason) - allowed
            if extra:
                problems.append(f"{item.name}: value_reason contains numbers outside the data ({sorted(map(str, extra))}).")
        placed: set[str] = set()
        for group in out.groups:
            if not group.need.strip() or len(group.need) > 40:
                problems.append("need must be 1-4 words.")
            if len(set(group.members)) != len(group.members):
                problems.append(f"Group '{group.need}' repeats a service.")
            for member in group.members:
                if member not in expected:
                    problems.append(f"'{member}' is not in the input - use exactly the given names.")
                elif member in placed:
                    problems.append(f"'{member}' is in two groups - each service in at most one.")
                elif member in unknown:
                    problems.append(f"'{member}' has known=false, so it cannot be in a group.")
                placed.add(member)
        return problems
