"""Subscription terms of service: sources -> chunks -> index (embeddings) -> conditions with quotes.

Sources in order: documents passed in Input, files data/terms/<name>.(txt|md|pdf|html),
the terms page from the catalog (when [terms] fetch_online = true).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from core.models import Subscription, Terms
from core.settings import get_settings
from tools.hooks.progress import report
from tools.scripts.terms_rag.extract import extract_terms
from tools.scripts.terms_rag.sources import (
    TermsDocument,
    from_catalog_url,
    from_user_folder,
)

NAME = "terms_rag"
LABEL = "Terms of service analysis"
CRITICAL = False
USES_LLM = True

__all__ = ["NAME", "LABEL", "CRITICAL", "Input", "Output", "run", "TermsDocument"]


class Input(BaseModel):
    subscriptions: list[Subscription]
    documents: list[TermsDocument] | None = None
    fetch_online: bool | None = None


class Output(BaseModel):
    terms: list[Terms] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def run(inp: Input) -> Output:
    settings = get_settings().terms
    fetch = settings.fetch_online if inp.fetch_online is None else inp.fetch_online
    given = {d.subscription: d for d in inp.documents or []}
    out = Output()

    for sub in inp.subscriptions:
        doc = given.get(sub.name)
        try:
            doc = doc or from_user_folder(sub.name)
            if doc is None and fetch:
                report(f"Downloading terms: {sub.name}", NAME)
                doc = from_catalog_url(sub.name, sub.service_id)
        except Exception as error:
            out.errors.append(f"{sub.name}: could not download the terms ({error}).")
            doc = None
        if doc is None:
            out.missing.append(sub.name)
            continue
        report(f"Analysing the terms: {sub.name}", NAME)
        out.terms.append(extract_terms(doc, sub.name, settings))
    return out
