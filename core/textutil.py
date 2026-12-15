"""Deterministic text helpers: amounts, numbers, name matching."""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

CURRENCY = r"zł|zl|pln|eur|euro|€|usd|\$|us\$|gbp|£"
NUMBER = (r"\d{1,3}(?:[  .]\d{3})+,\d{1,2}"
          r"|\d{1,3}(?:[ ,]\d{3})+\.\d{1,2}"
          r"|\d{1,3}(?:[  ]\d{3})+(?![.,]?\d)"
          r"|\d{1,6}(?:[.,]\d{1,2})?")
AMOUNT_RE = re.compile(
    rf"(?:(?P<pre>{CURRENCY})\s*)?(?<![\d.,])(?P<num>{NUMBER})(?![\d])\s*(?P<post>{CURRENCY})?",
    re.IGNORECASE,
)
NUMBER_RE = re.compile(r"(?<![\w.,])(?:" + NUMBER + r")(?![\d])")

CURRENCIES = {
    "zł": "PLN", "zl": "PLN", "pln": "PLN",
    "eur": "EUR", "euro": "EUR", "€": "EUR", "usd": "USD", "$": "USD", "us$": "USD", "gbp": "GBP", "£": "GBP",
}


def fold(text: str) -> str:
    """Lower case without diacritics - for comparisons."""
    text = text.replace("\u0142", "l").replace("\u0141", "L")  # l with stroke has no NFKD decomposition
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(c for c in normalized if not unicodedata.combining(c)).casefold()


def to_decimal(raw: str) -> Decimal | None:
    """49,99 / 49.99 / 1 234,50 / 1.234,50 / 1,234.50 -> Decimal."""
    cleaned = raw.replace(" ", "").replace(" ", "")
    match = re.search(r"[.,](\d{1,2})$", cleaned)
    if match:
        whole = re.sub(r"[.,]", "", cleaned[: match.start()])
        cleaned = f"{whole}.{match.group(1)}"
    else:
        cleaned = re.sub(r"[.,](?=\d{3}(?:\D|$))", "", cleaned).replace(",", ".")
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def find_amounts(text: str, require_currency: bool = False) -> list[tuple[Decimal, str | None, int]]:
    """Returns (amount, currency|None, position) for every amount in the text (currency before or after the amount)."""
    found = []
    for match in AMOUNT_RE.finditer(text):
        symbol = (match.group("pre") or match.group("post") or "").lower()
        currency = CURRENCIES.get(symbol)
        if require_currency and not currency:
            continue
        value = to_decimal(match.group("num"))
        if value is not None:
            found.append((value, currency, match.start("num")))
    return found


def numbers_in(text: str) -> set[Decimal]:
    values = set()
    for raw in NUMBER_RE.findall(text):
        value = to_decimal(raw)
        if value is not None:
            values.add(value.normalize())
    return values


def mentions(text: str, name: str) -> bool:
    return fold(name) in fold(text)


def match_name(name: str, candidates: list[str]) -> str | None:
    """Matches a name to an existing one: exactly, then 'contains' in both directions."""
    wanted = fold(name).strip()
    if not wanted:
        return None
    for candidate in candidates:
        if fold(candidate) == wanted:
            return candidate
    for candidate in candidates:
        folded = fold(candidate)
        if wanted in folded or folded in wanted:
            return candidate
    return None


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n{2,}", text)
    return [p.strip() for p in parts if p.strip()]
