"""Recognising intents in the user's text (rules, no model)."""

from __future__ import annotations

import re

from core.textutil import fold

ONE_PER_NEED = (
    r"\bone (of each|per (kind|type|need|category))\b",
    r"\b(just|only|a single|one)\s+(best\s+|good\s+)?(platform|service|subscription|app|streaming)",
    r"\blimit\w*\s+(\w+\s+){0,3}(platforms?|services?|subscriptions?|streaming)",
    r"(platforms?|services?|subscriptions?)\s+(\w+\s+){0,2}(down )?to (just )?one\b",
    r"\bone (for|to)\s+(music|listening|watching|films|movies|series|shows|games|gaming|reading)",
    r"(overlap|duplicat|redundan|instead of several|fewer platforms)",
)


def wants_one_per_need(text: str) -> bool:
    """Whether the user wants to keep one service of each kind ("one for music, one for films")."""
    folded = fold(text)
    return any(re.search(pattern, folded) for pattern in ONE_PER_NEED)
