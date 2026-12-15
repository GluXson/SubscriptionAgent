"""LLM task: explanation of the analysis result; numbers and names only from facts, template as a fallback."""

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


def _pln(value) -> str:
    return f"{Decimal(str(value)):,.2f} PLN"


def template_explanation(facts: dict) -> str:
    """Explanation built without the model (Markdown) - always consistent with the facts."""
    cancel, keep = facts.get("cancel", []), facts.get("keep", [])
    if not cancel:
        return "In this variant everything stays - no service is clearly weak for its price."
    names = ", ".join(f"**{c['name']}**" for c in cancel)
    text = f"I suggest cancelling: {names}. "
    text += f"You save **{_pln(facts['monthly_savings'])} per month** ({_pln(facts['yearly_savings'])} per year)."
    if keep:
        text += " The other services stay - they give more for their price."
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
            problems.append("The explanation must have 30 to 1500 characters.")
        extra = numbers_in(out) - allowed_numbers(inp.facts)
        if extra:
            shown = ", ".join(sorted(str(n) for n in extra))
            problems.append(f"Numbers not in the data: {shown}. Use only numbers from the facts.")
        missing = [i["name"] for i in inp.facts.get("cancel", []) if not mentions(out, i["name"])]
        if missing:
            problems.append(f"The explanation must mention: {', '.join(missing)}.")
        return problems

    def fallback(self, inp: ExplainInput) -> str:
        return template_explanation(inp.facts)
