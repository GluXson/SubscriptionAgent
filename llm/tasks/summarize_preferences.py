"""Summary of the goal and settings (in natural English) - before the question "Should it stay like this?".

Validation: no amounts or numbers outside the facts, all "keep" services mentioned,
no weights/multipliers/thresholds or values in brackets.
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel

from core.textutil import fold, mentions, numbers_in
from llm.task import LLMTask
from llm.tasks.explain_result import allowed_numbers

TECHNICAL = ("multiplier", "weight", "×", "score", "threshold", "fuzzy", "coefficient")


class SummaryInput(BaseModel):
    facts: dict


class SummarizePreferences(LLMTask[SummaryInput, str]):
    name = "summarize_preferences"
    prompt = "summarize_preferences"
    output_model = None
    max_tokens = 220
    max_chars = 520
    max_attempts = 3

    def render(self, inp: SummaryInput) -> str:
        return json.dumps(inp.facts, ensure_ascii=False, indent=2, default=str)

    def validate(self, inp: SummaryInput, out: str) -> list[str]:
        problems = []
        folded = fold(out)
        if len(out) < 40:
            problems.append("Write 2-4 full sentences.")
        if any(word in folded for word in TECHNICAL) or re.search(r"\([^)]*\d[^)]*\)", out):
            problems.append("No weights, multipliers, thresholds or numbers in brackets - write in plain language.")
        extra = numbers_in(out) - allowed_numbers(inp.facts)
        if extra:
            problems.append(f"Numbers outside the facts: {sorted(map(str, extra))}.")
        if re.search(r"\d\s*(zl|pln|zł)", out, re.I):
            problems.append("No amounts - the goal is not based on an amount.")
        missing = [name for name in inp.facts.get("keep", []) if not mentions(out, name)]
        if missing:
            problems.append(f"Mention the services that stay: {', '.join(missing)}.")
        if out.rstrip().endswith("?"):
            problems.append("Do not end with a question - the app adds the question.")
        if re.search(r"^\s*[-*•]|\n\s*[-*•]", out):
            problems.append("No lists - plain sentences.")
        return problems
