"""Extracting conditions from terms of service. Every value has a verbatim quote checked against the text."""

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
    "notice_period": ("Notice period and deadline for cancelling the subscription before renewal",
                      ("notice", "cancel", "terminat", "billing period")),
    "penalty": ("Penalty or fee for early termination of the contract",
                ("penalt", "fee", "early", "terminat")),
    "refund": ("Refund of money after cancelling the subscription", ("refund", "reimburs", "money back")),
    "auto_renewal": ("Automatic renewal of the subscription", ("automatic", "renew", "renewal")),
    "cancel_method": ("How to cancel the subscription and where to do it", ("cancel", "settings", "account")),
}

DURATION_RE = re.compile(r"(\d+)\s*(days?|weeks?|months?)")
ANY_TIME = ("at any time", "anytime", "whenever you want")
NEGATED_PENALTY_RE = re.compile(r"(no (cancellation |termination |early termination )?(fees?|penalt\w*)"
                                r"|without (any )?(fees?|penalt\w*)|(do|does|will) not charge (any )?(fees?|penalt\w*))")


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", fold(text)).strip()


def notice_days(text: str) -> int | None:
    folded = fold(text)
    if any(phrase in folded for phrase in ANY_TIME):
        return 0
    match = DURATION_RE.search(folded)
    if not match:
        return None
    number, unit = int(match.group(1)), match.group(2)
    if unit.startswith("week"):
        return number * 7
    if unit.startswith("month"):
        return number * 30
    return number


def _derive(terms: Terms) -> Terms:
    if terms.notice_period:
        terms.notice_days = notice_days(terms.notice_period.quote) or notice_days(terms.notice_period.value)
    if terms.penalty:
        terms.has_penalty = not NEGATED_PENALTY_RE.search(fold(terms.penalty.quote))
    if terms.auto_renewal:
        folded = fold(terms.auto_renewal.quote)
        terms.renews_automatically = not any(w in folded for w in ("does not renew", "will not renew", "not renewed"))
    return terms


def _rule_field(field: str, text: str) -> TermField | None:
    folded = fold(text)
    if field == "notice_period":
        if any(w in folded for w in ("notice", "cancel", "terminat")) and (
                DURATION_RE.search(folded) or any(phrase in folded for phrase in ANY_TIME)):
            days = notice_days(text)
            value = "at any time" if days == 0 else (f"{days} days" if days else "")
            return TermField(value=value or "see quote", quote=text)
    elif field == "penalty":
        if re.search(r"\bpenalt(y|ies)\b", folded) or re.search(r"(early )?(termination|cancellation) fee", folded):
            value = "no penalties" if NEGATED_PENALTY_RE.search(folded) else "penalty/fee applies"
            return TermField(value=value, quote=text)
    elif field == "refund":
        if "refund" in folded or "reimburs" in folded:
            negative = re.search(r"(no refunds?|non-refundable|not (be )?refund\w*|(do|does|will) not (provide|issue|give) (any )?refunds?)", folded)
            return TermField(value="no refund" if negative else "refund possible", quote=text)
    elif field == "auto_renewal":
        if "automatic" in folded and "renew" in folded:
            return TermField(value="renews automatically", quote=text)
    elif field == "cancel_method":
        if "cancel" in folded and any(w in folded for w in ("settings", "account", "page", "form")):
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
