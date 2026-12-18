"""LLM task: what unknown domains from the history are - a paid service, a shop/site with a paid programme
(e.g. Allegro -> Allegro Smart!), an ordinary site or "don't know". One request for all domains."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

from llm.task import LLMTask


class DomainInfo(BaseModel):
    domain: str
    visits: int
    active_days: int
    billing_paths: list[str]
    sample_paths: list[str] = []
    similar_known: list[str] = []  # RAG: the most similar known services from the catalog (reference only)


class ClassifyDomainsInput(BaseModel):
    domains: list[DomainInfo]


class DomainVerdict(BaseModel):
    domain: str
    kind: Literal["subscription", "program", "none", "unknown"]
    service_name: str


class ClassifyDomainsOutput(BaseModel):
    domains: list[DomainVerdict]


class ClassifyDomains(LLMTask[ClassifyDomainsInput, ClassifyDomainsOutput]):
    """One request for all unknown domains (instead of a separate one for each - much faster)."""

    name = "classify_domains"
    prompt = "classify_domains"
    output_model = ClassifyDomainsOutput
    max_tokens = 1500

    def validate(self, inp: ClassifyDomainsInput, out: ClassifyDomainsOutput) -> list[str]:
        problems = []
        expected = [d.domain for d in inp.domains]
        got = [v.domain for v in out.domains]
        if sorted(got) != sorted(expected):
            missing = sorted(set(expected) - set(got))
            extra = sorted(set(got) - set(expected))
            problems.append(f"The answer must contain every domain exactly once. Missing: {missing}, extra: {extra}.")
        for verdict in out.domains:
            name = verdict.service_name.strip()
            if verdict.kind == "subscription" and not name:
                problems.append(f"{verdict.domain}: for kind=subscription give service_name.")
            if verdict.kind == "program" and (not name or name.lower() == verdict.domain.lower()):
                problems.append(f"{verdict.domain}: for kind=program give the name of the paid programme "
                                "(e.g. 'Allegro Smart!'), not the domain.")
            if len(name) > 40 or re.search(r"https?://|www\.|[{}<>]", name):
                problems.append(f"{verdict.domain}: service_name must be a short service name, without addresses.")
        return problems

    def fallback(self, inp: ClassifyDomainsInput) -> ClassifyDomainsOutput:
        return ClassifyDomainsOutput(domains=[
            DomainVerdict(domain=d.domain, kind="unknown", service_name=d.domain)
            for d in inp.domains
        ])
