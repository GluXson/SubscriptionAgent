"""Uzasadnienie wariantow (LLM) + weryfikacja: najpierw deterministyczna, potem niezalezna instancja modelu.

Jesli tekst modelu nie przejdzie weryfikacji, uzytkownik dostaje uzasadnienie z szablonu
(zawsze zgodne z faktami), a wykryte problemy sa zapisane w Verification.
"""

from __future__ import annotations

from pydantic import BaseModel

from core.models import Preferences, ScoredSubscription, Variant, Verification
from core.textutil import numbers_in
from llm.tasks.explain_result import (
    ExplainInput,
    ExplainResult,
    allowed_numbers,
    template_explanation,
)
from llm.tasks.verify_explanation import VerifyExplanation, VerifyInput

NAME = "explain"
LABEL = "Uzasadnienie i weryfikacja"
CRITICAL = True


class Input(BaseModel):
    variants: list[Variant]
    items: list[ScoredSubscription]
    preferences: Preferences


class Output(BaseModel):
    variants: list[Variant]


def facts_for(variant: Variant, items: list[ScoredSubscription]) -> dict:
    selection = variant.selection

    def describe(decision) -> dict:
        return {"name": decision.name, "monthly_price": str(decision.monthly_price) if decision.monthly_price else None,
                "dlaczego": decision.reason}

    return {
        "variant": selection.title,
        "cancel": [describe(d) for d in selection.decisions if d.action == "cancel"],
        "keep": [describe(d) for d in selection.decisions if d.action == "keep"],
        "monthly_savings": str(selection.monthly_savings),
        "yearly_savings": str(selection.yearly_savings),
    }


def run(inp: Input) -> Output:
    out = []
    for variant in inp.variants:
        facts = facts_for(variant, inp.items)
        result = ExplainResult().run(ExplainInput(facts=facts))
        text = result.value or template_explanation(facts)
        source = "llm" if result.source == "llm" else "template"
        verification = Verification(checks=["liczby z faktow", "nazwy uslug"])

        if source == "llm":
            extra = numbers_in(text) - allowed_numbers(facts)
            if extra:
                verification.issues.append(f"Liczby spoza danych: {sorted(map(str, extra))}")
            check = VerifyExplanation().run(VerifyInput(facts=facts, explanation=text))
            if check.value is not None:
                verification.checks.append("niezalezny weryfikator (LLM)")
                if not check.value.ok:
                    verification.issues.extend(check.value.issues)
            verification.ok = not verification.issues
            if not verification.ok:
                text, source = template_explanation(facts), "template"
        else:
            verification.ok = True
            verification.checks = ["szablon budowany z faktow"]

        out.append(variant.model_copy(update={
            "explanation": text, "explanation_source": source, "verification": verification,
        }))
    return Output(variants=out)
