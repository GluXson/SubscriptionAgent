"""Zawsze dwa rozwiazania do pokazania: zrownowazone i oszczedniejsze (solver dba, zeby sie roznily)."""

from __future__ import annotations

from pydantic import BaseModel

from core.models import Preferences, Selection, Variant

NAME = "variants"
LABEL = "Przygotowanie wariantów"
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
        return Output(variants=variants, reason="Oba warianty są takie same – nie ma więcej rozsądnych cięć.")
    return Output(variants=variants, reason="Drugi wariant tnie śmielej.")
