"""Rozpoznawanie zamiarow w tekscie uzytkownika (reguly, bez modelu)."""

from __future__ import annotations

import re

from core.textutil import fold

ONE_PER_NEED = (
    r"\bpo jedn(ej|ym|a)\b",
    r"\bjedn(a|ej|o|ym)\s+(najlepsz\w*\s+|dobr\w*\s+)?(platform|uslug|serwis|subskrypc|aplikac|streaming)",
    r"ogranicz\w*\s+(\w+\s+){0,2}(platform|serwis|uslug|subskrypc|streaming)",
    r"(platform|serwis|uslug|subskrypc)\w*\s+(\w+\s+){0,2}do\s+jedn",
    r"\bjedn\w*\s+do\s+(muzyki|sluchania|ogladania|filmow|seriali|gier|czytania)",
    r"(dubl|powiel|nakladaj\w* sie|zamiast kilku|mniej platform)",
)


def wants_one_per_need(text: str) -> bool:
    """Czy uzytkownik chce zostawic po jednej usludze danego rodzaju ("jedna do muzyki, jedna do filmow")."""
    folded = fold(text)
    return any(re.search(pattern, folded) for pattern in ONE_PER_NEED)
