"""Always two solutions to show: balanced and thriftier (the solver makes sure they differ)."""

from __future__ import annotations

from pydantic import BaseModel

from core.models import Preferences, Selection, Variant

NAME = "variants"
LABEL = "Preparing variants"
CRITICAL = True

ORDER = ("balanced", "thrifty")


class Input(BaseModel):
    selections: list[Selection]
    preferences: Preferences


class Output(BaseModel):
    variants: list[Variant]
    reason: str = ""


def run(inp: Input) -> Output:
    by_strategy = {s.strategy: s for s in inp.selections}
    chosen = [by_strategy[k] for k in ORDER if k in by_strategy] or inp.selections[:2]
    variants = [Variant(selection=s) for s in chosen]
    if len(variants) == 2 and set(variants[0].selection.cancel) == set(variants[1].selection.cancel):
        return Output(variants=variants, reason="Both variants are the same - there are no more sensible cuts.")
    return Output(variants=variants, reason="The second variant cuts more boldly.")
