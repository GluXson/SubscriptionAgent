"""Zadanie LLM: uzasadnienie wyniku analizy; liczby i nazwy tylko z faktow, szablon jako plan awaryjny."""

from __future__ import annotations

import json
from decimal import Decimal

from pydantic import BaseModel

from core.textutil import mentions, numbers_in
from llm.task import LLMTask


class ExplainInput(BaseModel):
    facts: dict


def allowed_numbers(facts: dict) -> set[Decimal]:
    allowed = numbers_in(json.dumps(facts, ensure_ascii=False, default=str))
    return allowed | {Decimal(i) for i in range(13)}


def _zl(value) -> str:
    return f"{Decimal(str(value)):,.2f} zł".replace(",", " ").replace(".", ",")


def template_explanation(facts: dict) -> str:
    """Uzasadnienie budowane bez modelu (Markdown) - zawsze zgodne z faktami."""
    cancel, keep = facts.get("cancel", []), facts.get("keep", [])
    if not cancel:
        return "W tym wariancie wszystko zostaje – żadna usługa nie wypada wyraźnie słabo za swoją cenę."
    names = ", ".join(f"**{c['name']}**" for c in cancel)
    text = f"Proponuję zrezygnować z: {names}. "
    text += f"Oszczędzasz **{_zl(facts['monthly_savings'])} miesięcznie** ({_zl(facts['yearly_savings'])} rocznie)."
    if keep:
        text += " Pozostałe usługi zostają – dają więcej za swoją cenę."
    return text


class ExplainResult(LLMTask[ExplainInput, str]):
    name = "explain_result"
    prompt = "explain_result"
    output_model = None
    max_tokens = 350

    def render(self, inp: ExplainInput) -> str:
        return json.dumps(inp.facts, ensure_ascii=False, indent=2, default=str)

    def validate(self, inp: ExplainInput, out: str) -> list[str]:
        problems = []
        if not 30 <= len(out) <= 1500:
            problems.append("Uzasadnienie ma miec od 30 do 1500 znakow.")
        extra = numbers_in(out) - allowed_numbers(inp.facts)
        if extra:
            shown = ", ".join(sorted(str(n) for n in extra))
            problems.append(f"Liczby spoza danych: {shown}. Uzywaj tylko liczb z faktow.")
        missing = [i["name"] for i in inp.facts.get("cancel", []) if not mentions(out, i["name"])]
        if missing:
            problems.append(f"Uzasadnienie musi wymienic: {', '.join(missing)}.")
        return problems

    def fallback(self, inp: ExplainInput) -> str:
        return template_explanation(inp.facts)
