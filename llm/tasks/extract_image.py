"""Zadanie LLM (wizyjne): subskrypcje z obrazu - strony faktury PDF, paragonu albo zrzutu ekranu.

Kazda pozycja ma dowod: dosłownie przepisany fragment obrazu z kwota (evidence) i z okresem
(period_evidence). Python sprawdza, ze kwota wystepuje w dowodzie (i w warstwie tekstowej PDF,
gdy jest) - zmyslona kwota wraca do modelu jako blad. Okres bez dowodu staje sie "unknown".
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from core.textutil import find_amounts, fold, numbers_in
from llm.task import LLMTask

YEARLY = re.compile(r"rocz|\brok\b|\blat\b|annual|year|12\s*mies|/\s*r\b|/\s*rok")
MONTHLY = re.compile(r"miesi|\bmies\b|/\s*m(c|ies)?\b|month|/\s*mo\b")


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
    """Okres tylko wtedy, gdy wynika z przepisanego tekstu; inaczej "unknown"."""
    evidence = fold(f"{item.period_evidence} {item.evidence}")
    if item.period == "yearly" and YEARLY.search(evidence):
        return "yearly"
    if item.period == "monthly" and MONTHLY.search(evidence):
        return "monthly"
    return "unknown"


class ExtractFromImage(LLMTask[ImageInput, ImageOutput]):
    """Faktura (strona PDF jako obraz), paragon, zrzut ekranu z telefonu lub z Messengera."""

    name = "extract_image"
    prompt = "extract_image"
    output_model = ImageOutput
    max_tokens = 900
    max_attempts = 3
    use_vision = True

    def render(self, inp: ImageInput) -> str:
        parts = ["Odczytaj płatne subskrypcje z załączonego obrazu.", inp.hint]
        if inp.text.strip():
            parts.append("Warstwa tekstowa tego dokumentu (pomocniczo; kwoty przepisuj tak, jak są na obrazie):\n"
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
                problems.append("Każda pozycja potrzebuje krótkiej nazwy usługi (service).")
            if not 0 < item.amount < 100_000:
                problems.append(f"Kwota {item.amount} jest nieprawidłowa - przepisz kwotę z obrazu.")
            elif not item.evidence.strip():
                problems.append(f"{item.service}: evidence musi zawierać przepisany z obrazu fragment z kwotą.")
            elif not amount_in(item.evidence, item.amount):
                problems.append(f"{item.service}: kwoty {item.amount} nie ma w evidence „{item.evidence[:80]}” - "
                                "przepisz kwotę dokładnie z obrazu.")
            elif text_amounts and not amount_in(inp.text, item.amount):
                problems.append(f"{item.service}: kwoty {item.amount} nie ma w tekście dokumentu - "
                                "sprawdź, czy to kwota do zapłaty.")
            key = (fold(item.service), round(item.amount, 2))
            if key in seen:
                problems.append(f"Pozycja {item.service} {item.amount} jest powtórzona.")
            seen.add(key)
        return problems
