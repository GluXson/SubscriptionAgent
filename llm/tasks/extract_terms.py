"""Zadanie LLM: warunki z fragmentow regulaminu (wypowiedzenie, kary, zwroty...), kazda wartosc z cytatem."""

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
    """Model proponuje wartosci z cytatami; tool odrzuca cytaty, ktorych nie ma w tekscie."""

    name = "extract_terms"
    prompt = "extract_terms"
    output_model = TermsOutput
    max_tokens = 700

    def validate(self, inp: TermsInput, out: TermsOutput) -> list[str]:
        problems = []
        for field in FIELDS:
            answer: FieldAnswer = getattr(out, field)
            if answer.found and (not answer.value.strip() or not answer.quote.strip()):
                problems.append(f"{field}: przy found=true podaj value i quote.")
        return problems
