"""Usuwanie danych wrazliwych przed zapisem do logow."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

URL_RE = re.compile(r"(https?://[^\s?#\"']+)[?#][^\s\"']*")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
LONG_NUMBER_RE = re.compile(r"\b\d[\d -]{8,}\d\b")

MAX_STRING = 400
MAX_ITEMS = 20


def redact_text(text: str) -> str:
    text = URL_RE.sub(r"\1?…", text)
    text = EMAIL_RE.sub("<email>", text)
    text = LONG_NUMBER_RE.sub("<numer>", text)
    if len(text) > MAX_STRING:
        text = text[:MAX_STRING] + f"… (+{len(text) - MAX_STRING} znakow)"
    return text


def redact(value: Any, depth: int = 0) -> Any:
    if depth > 6:
        return "…"
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(k): redact(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        out = [redact(v, depth + 1) for v in items[:MAX_ITEMS]]
        if len(items) > MAX_ITEMS:
            out.append(f"… (+{len(items) - MAX_ITEMS} elementow)")
        return out
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_text(str(value))
