"""LLM task (vision): subscriptions from an image - PDF invoice pages, a receipt or a screenshot.

Every item has evidence: a verbatim fragment of the image with the amount (evidence) and with the period
(period_evidence). Python checks that the amount occurs in the evidence (and in the PDF text layer,
when there is one) - an invented amount goes back to the model as an error. A period without evidence becomes "unknown".
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from core.textutil import find_amounts, fold, numbers_in
from llm.task import LLMTask

YEARLY = re.compile(r"annual|year|12\s*months?|/\s*yr\b|/\s*y\b")
MONTHLY = re.compile(r"month|/\s*mo\b|/\s*m\b")


class ImageInput(BaseModel):
    image_b64: str
    hint: str = ""
    text: str = ""


class ImageItem(BaseModel):
    service: str
    amount: float
    currency: Literal["PLN", "EUR", "USD", "GBP"]
    period: Literal["monthly", "yearly", "unknown"]
    date: str = ""
    evidence: str = ""
    period_evidence: str = ""


class ImageOutput(BaseModel):
    document_type: Literal["invoice", "receipt", "screenshot", "other"]
    items: list[ImageItem]


def _amount(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def amount_in(text: str, value: float) -> bool:
    wanted = _amount(value)
    found = {a.quantize(Decimal("0.01")) for a, _, _ in find_amounts(text)}
    found |= {Decimal(n).quantize(Decimal("0.01")) for n in numbers_in(text)}
    return wanted in found


def supported_period(item: ImageItem) -> Literal["monthly", "yearly", "unknown"]:
    """The period only when it follows from the transcribed text; otherwise "unknown"."""
    evidence = fold(f"{item.period_evidence} {item.evidence}")
    if item.period == "yearly" and YEARLY.search(evidence):
        return "yearly"
    if item.period == "monthly" and MONTHLY.search(evidence):
        return "monthly"
    return "unknown"


class ExtractFromImage(LLMTask[ImageInput, ImageOutput]):
    """An invoice (PDF page as an image), a receipt, a phone or Messenger screenshot."""

    name = "extract_image"
    prompt = "extract_image"
    output_model = ImageOutput
    max_tokens = 900
    max_attempts = 3
    use_vision = True

    def render(self, inp: ImageInput) -> str:
        parts = ["Read the paid subscriptions from the attached image.", inp.hint]
        if inp.text.strip():
            parts.append("Text layer of this document (auxiliary; copy amounts exactly as they appear in the image):\n"
                         + inp.text.strip()[:4000])
        return "\n\n".join(p for p in parts if p).strip()

    def images(self, inp: ImageInput) -> list[str] | None:
        return [inp.image_b64]

    def validate(self, inp: ImageInput, out: ImageOutput) -> list[str]:
        problems = []
        seen = set()
        text_amounts = bool(find_amounts(inp.text)) if inp.text else False
        for item in out.items:
            if not item.service.strip() or len(item.service) > 60:
                problems.append("Every item needs a short service name (service).")
            if not 0 < item.amount < 100_000:
                problems.append(f"Amount {item.amount} is invalid - copy the amount from the image.")
            elif not item.evidence.strip():
                problems.append(f"{item.service}: evidence must contain a fragment with the amount copied from the image.")
            elif not amount_in(item.evidence, item.amount):
                problems.append(f"{item.service}: the amount {item.amount} is not in the evidence \"{item.evidence[:80]}\" - "
                                "copy the amount exactly from the image.")
            elif text_amounts and not amount_in(inp.text, item.amount):
                problems.append(f"{item.service}: the amount {item.amount} is not in the document text - "
                                "check that it is the amount due.")
            key = (fold(item.service), round(item.amount, 2))
            if key in seen:
                problems.append(f"Item {item.service} {item.amount} is duplicated.")
            seen.add(key)
        return problems
