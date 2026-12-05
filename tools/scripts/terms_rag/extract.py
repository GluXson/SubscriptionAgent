"""Wyciaganie warunkow z regulaminu. Kazda wartosc ma doslowny cytat sprawdzony w tekscie."""

from __future__ import annotations

import re

from core.models import TermField, Terms
from core.settings import TermsSettings
from core.textutil import fold, sentences
from llm.tasks.extract_terms import FIELDS, ExtractTerms, TermsChunk, TermsInput
from tools.scripts.terms_rag.chunking import chunk_text
from tools.scripts.terms_rag.index import ChunkIndex
from tools.scripts.terms_rag.sources import TermsDocument

FIELD_QUERIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "notice_period": ("Okres wypowiedzenia i termin anulowania subskrypcji przed odnowieniem",
                      ("wypowiedz", "anulow", "rezygnac", "okres rozliczeniow")),
    "penalty": ("Kara lub oplata za wczesniejsze zakonczenie umowy",
                ("kar", "oplat", "wczesniejsz", "przedterminow")),
    "refund": ("Zwrot pieniedzy po anulowaniu subskrypcji", ("zwrot", "zwraca", "refund")),
    "auto_renewal": ("Automatyczne odnowienie subskrypcji", ("automatycz", "odnawia", "odnowien")),
    "cancel_method": ("Jak anulowac subskrypcje, gdzie to zrobic", ("anulow", "zrezygnow", "ustawieni", "konto")),
}

DURATION_RE = re.compile(r"(\d+)\s*(dni|dnia|dzien|tydzien|tygodni\w*|miesiac\w*|miesiec\w*|miesiecy)")
NEGATED_PENALTY_RE = re.compile(r"(bez (zadnych )?(kar|oplat)|nie pobier\w* (zadnych )?(kar|oplat)|brak (kar|oplat))")


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", fold(text)).strip()


def notice_days(text: str) -> int | None:
    folded = fold(text)
    if "w dowolnym momencie" in folded or "w kazdej chwili" in folded:
        return 0
    match = DURATION_RE.search(folded)
    if not match:
        return None
    number, unit = int(match.group(1)), match.group(2)
    if unit.startswith("tydz") or unit.startswith("tygod"):
        return number * 7
    if unit.startswith("miesi"):
        return number * 30
    return number


def _derive(terms: Terms) -> Terms:
    if terms.notice_period:
        terms.notice_days = notice_days(terms.notice_period.quote) or notice_days(terms.notice_period.value)
    if terms.penalty:
        terms.has_penalty = not NEGATED_PENALTY_RE.search(fold(terms.penalty.quote))
    if terms.auto_renewal:
        terms.renews_automatically = "nie odnawia" not in fold(terms.auto_renewal.quote)
    return terms


def _rule_field(field: str, text: str) -> TermField | None:
    folded = fold(text)
    if field == "notice_period":
        if any(w in folded for w in ("wypowiedz", "anulow", "rezygn")) and (
                DURATION_RE.search(folded) or "w dowolnym momencie" in folded or "w kazdej chwili" in folded):
            days = notice_days(text)
            value = "w dowolnym momencie" if days == 0 else (f"{days} dni" if days else "")
            return TermField(value=value or "patrz cytat", quote=text)
    elif field == "penalty":
        if re.search(r"\bkar(a|y|e|ę)?\b", folded) or re.search(r"oplat\w* za (wczesniejsz|przedterminow)", folded):
            value = "brak kar" if NEGATED_PENALTY_RE.search(folded) else "przewidziana kara/opłata"
            return TermField(value=value, quote=text)
    elif field == "refund":
        if "zwrot" in folded or "zwraca" in folded:
            negative = re.search(r"(nie (zwracamy|przysluguje|dokonujemy)|bez zwrotu|nie podlega\w* zwrotowi)", folded)
            return TermField(value="brak zwrotu" if negative else "zwrot możliwy", quote=text)
    elif field == "auto_renewal":
        if "automatycz" in folded and "odnaw" in folded:
            return TermField(value="odnawia się automatycznie", quote=text)
    elif field == "cancel_method":
        if any(w in folded for w in ("anulow", "zrezygnow")) and any(w in folded for w in ("ustawieni", "konto", "kontu", "strona", "formularz")):
            return TermField(value=text[:120], quote=text)
    return None


def extract_with_rules(chunks: list[str], picked: dict[str, list[int]]) -> dict[str, TermField]:
    found: dict[str, TermField] = {}
    for field in FIELDS:
        for index in picked.get(field, []):
            for sentence in sentences(chunks[index]):
                answer = _rule_field(field, sentence)
                if answer:
                    found[field] = answer
                    break
            if field in found:
                break
    return found


def extract_with_llm(service: str, chunks: list[str], ids: list[int]) -> dict[str, TermField]:
    selected = [TermsChunk(id=i, text=chunks[i]) for i in ids]
    result = ExtractTerms().run(TermsInput(service=service, chunks=selected))
    if result.source != "llm" or result.value is None:
        return {}
    haystack = _squash(" ".join(c.text for c in selected))
    verified: dict[str, TermField] = {}
    for field in FIELDS:
        answer = getattr(result.value, field)
        quote = answer.quote.strip().strip('"„”')
        if answer.found and len(quote) >= 12 and _squash(quote) in haystack:
            verified[field] = TermField(value=answer.value.strip(), quote=quote)
    return verified


def extract_terms(doc: TermsDocument, service: str, settings: TermsSettings) -> Terms:
    chunks = chunk_text(doc.text, settings.chunk_chars, settings.chunk_overlap)
    index = ChunkIndex.build(doc.text, chunks)
    picked = {f: index.search(q, kw, settings.top_k) for f, (q, kw) in FIELD_QUERIES.items()}

    ordered: list[int] = []
    for ids in picked.values():
        ordered += [i for i in ids if i not in ordered]
    ordered = ordered[: settings.max_chunks]

    llm_fields = extract_with_llm(service, chunks, ordered) if ordered else {}
    rule_fields = extract_with_rules(chunks, picked)
    fields = {**rule_fields, **llm_fields}

    terms = Terms(
        subscription=service,
        source=doc.source,
        method="llm" if llm_fields else "rules",
        **fields,
    )
    return _derive(terms)
