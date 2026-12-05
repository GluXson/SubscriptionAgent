"""Zadanie LLM: dane z faktury (usluga, kwota, waluta, okres), sprawdzane z kwotami z tekstu PDF."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from core.catalog import find_by_name
from core.textutil import find_amounts, fold
from llm.task import LLMTask

TOTAL_WORDS = [("do zaplaty", "amount due", "to pay", "naleznosc"), ("brutto", "gross", "total"),
               ("razem", "suma", "kwota", "amount")]
NOT_TOTAL = ("netto", "net ", "vat", "podatek", "tax", "rabat", "discount")
LEGAL = re.compile(r"(?<!\w)(sp\.?\s*z\s*o\.?\s*o\.?|s\.a\.|b\.v\.|bv|sa|ltd\.?|limited|llc|inc\.?|gmbh|ab|"
                   r"international|operations|polska|poland|ireland)(?!\w)", re.I)


class InvoiceInput(BaseModel):
    text: str | None = None
    image_b64: str | None = None


class InvoiceOutput(BaseModel):
    service: str
    amount: float
    currency: Literal["PLN", "EUR", "USD", "GBP"]
    period: Literal["monthly", "yearly", "unknown"]
    date: str = ""


def guess_period(text: str) -> Literal["monthly", "yearly", "unknown"]:
    folded = fold(text)
    if re.search(r"\b(roczn|rok\b|12 mies|annual|yearly)", folded):
        return "yearly"
    if re.search(r"(miesi|monthly|/mies)", folded):
        return "monthly"
    return "unknown"


def amounts_from_text(text: str) -> tuple[Decimal, str] | None:
    """Kwota do zaplaty: najpierw linie "do zaplaty", potem "brutto/total", potem "razem/suma/kwota"
    (bez linii z netto i VAT); gdy brak - najwieksza kwota z waluta."""
    lines = [(fold(line), line) for line in text.splitlines()]
    for words in TOTAL_WORDS:
        for folded, line in reversed(lines):
            if any(w in folded for w in words) and not any(w in folded for w in NOT_TOTAL):
                found = find_amounts(line, require_currency=True) or find_amounts(line)
                if found:
                    value, currency, _ = found[-1]
                    return value, currency or "PLN"
    best: tuple[Decimal, str] | None = None
    for value, currency, _ in find_amounts(text, require_currency=True):
        if best is None or value > best[0]:
            best = (value, currency or "PLN")
    return best


def seller_name(text: str) -> str:
    """Nazwa sprzedawcy z pierwszej linii dokumentu, bez formy prawnej ("DAZN Limited" -> "DAZN")."""
    for line in text.splitlines():
        line = line.strip()
        if len(line) >= 2 and not any(ch.isdigit() for ch in line[:3]):
            name = re.sub(r"\s{2,}", " ", LEGAL.sub("", line)).strip(" ,.-")
            if 1 < len(name) <= 40:
                return name
            break
    return ""


class ExtractInvoiceText(LLMTask[InvoiceInput, InvoiceOutput]):
    name = "extract_invoice"
    prompt = "extract_invoice"
    output_model = InvoiceOutput
    max_tokens = 250

    def render(self, inp: InvoiceInput) -> str:
        return (inp.text or "")[:6000]

    def validate(self, inp: InvoiceInput, out: InvoiceOutput) -> list[str]:
        problems = []
        if out.amount <= 0:
            problems.append("amount musi byc dodatnia kwota z faktury.")
        if not out.service.strip():
            problems.append("Podaj nazwe uslugi (service).")
        if inp.text:
            in_text = {value.quantize(Decimal("0.01")) for value, _, _ in find_amounts(inp.text)}
            if Decimal(str(out.amount)).quantize(Decimal("0.01")) not in in_text:
                problems.append(f"Kwota {out.amount} nie wystepuje w tekscie faktury.")
        return problems

    def fallback(self, inp: InvoiceInput) -> InvoiceOutput | None:
        if not inp.text:
            return None
        found = amounts_from_text(inp.text)
        if not found:
            return None
        service = find_by_name(inp.text)
        currency = found[1] if found[1] in {"PLN", "EUR", "USD", "GBP"} else "PLN"
        return InvoiceOutput(
            service=service.name if service else seller_name(inp.text),
            amount=float(found[0]),
            currency=currency,  # type: ignore[arg-type]
            period=guess_period(inp.text),
        )
