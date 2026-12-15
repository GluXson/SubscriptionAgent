"""LLM task: invoice data (service, amount, currency, period), checked against the amounts in the PDF text."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from core.catalog import find_by_name
from core.textutil import find_amounts, fold
from llm.task import LLMTask

TOTAL_WORDS = [("amount due", "total due", "to pay", "balance due"), ("gross", "total"),
               ("sum", "amount")]
NOT_TOTAL = ("net ", "net:", "vat", "tax", "discount")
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
    if re.search(r"\b(annual|yearly|per year|12 months)", folded):
        return "yearly"
    if re.search(r"(month|/mo\b)", folded):
        return "monthly"
    return "unknown"


def amounts_from_text(text: str) -> tuple[Decimal, str] | None:
    """Amount due: first lines with "amount due", then "gross/total", then "sum/amount"
    (skipping lines with net and VAT); if none - the largest amount with a currency."""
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
    """Seller name from the first line of the document, without the legal form ("DAZN Limited" -> "DAZN")."""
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
            problems.append("amount must be a positive amount from the invoice.")
        if not out.service.strip():
            problems.append("Give the service name (service).")
        if inp.text:
            in_text = {value.quantize(Decimal("0.01")) for value, _, _ in find_amounts(inp.text)}
            if Decimal(str(out.amount)).quantize(Decimal("0.01")) not in in_text:
                problems.append(f"Amount {out.amount} does not occur in the invoice text.")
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
