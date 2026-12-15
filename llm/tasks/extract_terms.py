"""LLM task: conditions from terms-of-service fragments (notice, penalties, refunds...), each value with a quote."""

from __future__ import annotations

from pydantic import BaseModel

from llm.task import LLMTask

FIELDS = ("notice_period", "penalty", "refund", "auto_renewal", "cancel_method")


class TermsChunk(BaseModel):
    id: int
    text: str


class TermsInput(BaseModel):
    service: str
    chunks: list[TermsChunk]


class FieldAnswer(BaseModel):
    found: bool
    value: str
    quote: str


class TermsOutput(BaseModel):
    notice_period: FieldAnswer
    penalty: FieldAnswer
    refund: FieldAnswer
    auto_renewal: FieldAnswer
    cancel_method: FieldAnswer


class ExtractTerms(LLMTask[TermsInput, TermsOutput]):
    """The model proposes values with quotes; the tool rejects quotes that are not in the text."""

    name = "extract_terms"
    prompt = "extract_terms"
    output_model = TermsOutput
    max_tokens = 700

    def validate(self, inp: TermsInput, out: TermsOutput) -> list[str]:
        problems = []
        for field in FIELDS:
            answer: FieldAnswer = getattr(out, field)
            if answer.found and (not answer.value.strip() or not answer.quote.strip()):
                problems.append(f"{field}: with found=true give value and quote.")
        return problems
