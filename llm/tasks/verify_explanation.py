"""LLM task: independent verification of the explanation against the facts."""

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
    """An independent instance: a new conversation, it sees only the facts and the finished text."""

    name = "verify_explanation"
    prompt = "verify_explanation"
    output_model = VerifyOutput
    max_tokens = 250
    max_attempts = 1

    def render(self, inp: VerifyInput) -> str:
        return json.dumps({"facts": inp.facts, "explanation": inp.explanation}, ensure_ascii=False, indent=2, default=str)

    def validate(self, inp: VerifyInput, out: VerifyOutput) -> list[str]:
        if not out.ok and not out.issues:
            return ["With ok=false list the problems in issues."]
        return []
