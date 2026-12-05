"""Zadanie LLM: niezalezna weryfikacja uzasadnienia wzgledem faktow."""

from __future__ import annotations

import json

from pydantic import BaseModel

from llm.task import LLMTask


class VerifyInput(BaseModel):
    facts: dict
    explanation: str


class VerifyOutput(BaseModel):
    ok: bool
    issues: list[str]


class VerifyExplanation(LLMTask[VerifyInput, VerifyOutput]):
    """Niezalezna instancja: nowa rozmowa, widzi tylko fakty i gotowy tekst."""

    name = "verify_explanation"
    prompt = "verify_explanation"
    output_model = VerifyOutput
    max_tokens = 250
    max_attempts = 1

    def render(self, inp: VerifyInput) -> str:
        return json.dumps({"fakty": inp.facts, "uzasadnienie": inp.explanation}, ensure_ascii=False, indent=2, default=str)

    def validate(self, inp: VerifyInput, out: VerifyOutput) -> list[str]:
        if not out.ok and not out.issues:
            return ["Przy ok=false wypisz problemy w issues."]
        return []
