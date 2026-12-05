"""Zadanie LLM: czym sa nieznane domeny z historii - platna usluga, sklep/serwis z platnym programem
(np. Allegro -> Allegro Smart!), zwykla strona albo "nie wiem". Jedno zapytanie dla wszystkich domen."""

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


class ClassifyDomainsInput(BaseModel):
    domains: list[DomainInfo]


class DomainVerdict(BaseModel):
    domain: str
    kind: Literal["subscription", "program", "none", "unknown"]
    service_name: str


class ClassifyDomainsOutput(BaseModel):
    domains: list[DomainVerdict]


class ClassifyDomains(LLMTask[ClassifyDomainsInput, ClassifyDomainsOutput]):
    """Jedno zapytanie dla wszystkich nieznanych domen (zamiast osobnego dla kazdej - duzo szybciej)."""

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
            problems.append(f"Odpowiedz musi zawierac kazda domene dokladnie raz. Brakuje: {missing}, nadmiarowe: {extra}.")
        for verdict in out.domains:
            name = verdict.service_name.strip()
            if verdict.kind == "subscription" and not name:
                problems.append(f"{verdict.domain}: dla kind=subscription podaj service_name.")
            if verdict.kind == "program" and (not name or name.lower() == verdict.domain.lower()):
                problems.append(f"{verdict.domain}: dla kind=program podaj nazwe platnego programu "
                                "(np. 'Allegro Smart!'), nie domene.")
            if len(name) > 40 or re.search(r"https?://|www\.|[{}<>]", name):
                problems.append(f"{verdict.domain}: service_name ma byc krotka nazwa uslugi, bez adresow.")
        return problems

    def fallback(self, inp: ClassifyDomainsInput) -> ClassifyDomainsOutput:
        return ClassifyDomainsOutput(domains=[
            DomainVerdict(domain=d.domain, kind="unknown", service_name=d.domain)
            for d in inp.domains
        ])
