"""Catalog of known services from config/services.toml."""

from __future__ import annotations

import re
import tomllib
from functools import lru_cache

from pydantic import BaseModel, Field

from core.models import Contract, Period, Plan
from core.paths import paths

MULTI_PART_SUFFIXES = {
    "com.pl", "net.pl", "org.pl", "edu.pl", "gov.pl", "info.pl", "biz.pl", "waw.pl",
    "co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "net.au", "co.jp", "co.nz",
    "com.br", "co.in", "com.tr", "com.mx", "co.za", "com.ua",
}


class Service(BaseModel):
    id: str
    name: str
    domains: list[str]
    categories: list[str] = Field(default_factory=list)
    requires_subscription: bool = False
    contract: Contract = "unknown"
    default_plan: str | None = None
    terms_url: str = ""
    plans: list[Plan] = Field(default_factory=list)

    def plan(self, name: str | None = None) -> Plan | None:
        wanted = name or self.default_plan
        for plan in self.plans:
            if plan.name == wanted:
                return plan
        return self.plans[0] if self.plans else None


def site_of(host: str) -> str:
    """Registrable domain (a heuristic without an external suffix list)."""
    host = host.lower().strip().strip(".")
    for prefix in ("www.", "m.", "mobile."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    if ".".join(parts[-2:]) in MULTI_PART_SUFFIXES:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def host_matches(host: str, domain: str) -> bool:
    host = host.lower()
    return host == domain or host.endswith("." + domain)


@lru_cache(maxsize=1)
def load_catalog() -> tuple[Service, ...]:
    file = paths.config / "services.toml"
    if not file.is_file():
        return ()
    raw = tomllib.loads(file.read_text(encoding="utf-8"))
    return tuple(Service.model_validate(item) for item in raw.get("service", []))


def find_by_host(host: str) -> Service | None:
    """Longest domain match (one.google.com wins over google.com)."""
    best: tuple[int, Service] | None = None
    for service in load_catalog():
        for domain in service.domains:
            if host_matches(host, domain) and (best is None or len(domain) > best[0]):
                best = (len(domain), service)
    return best[1] if best else None


def find_by_id(service_id: str | None) -> Service | None:
    return next((s for s in load_catalog() if s.id == service_id), None) if service_id else None


def find_by_name(text: str) -> Service | None:
    lowered = text.casefold()
    for service in sorted(load_catalog(), key=lambda s: -len(s.name)):
        names = {service.name.casefold(), service.id.replace("_", " ").casefold()}
        names |= {d.split(".")[0] for d in service.domains if len(d.split(".")[0]) > 3}
        if any(name and name in lowered for name in names):
            return service
    return None


def usage_key(host: str) -> str:
    """Aggregation key: the catalog host if it is more specific than the domain."""
    site = site_of(host)
    service = find_by_host(host)
    if service:
        for domain in service.domains:
            if host_matches(host, domain) and domain.count(".") > site.count("."):
                return domain
    return site


SUBSCRIPTION_PATH = re.compile(r"subscri|membership|premium|billing|/plans?\b|pricing"
                               r"|/upgrade|/renew|/smart|unlimited|/pass\b")
YEARLY_WORDS = re.compile(r"\byearly|\bannual|\byear\b|per year|/\s*y(ea)?r\b|12\s*months?|\b12\s*m\b")
MONTHLY_WORDS = re.compile(r"\bmonth|/\s*mo\b|\bmo\b")
BILLED_MONTHLY = re.compile(r"every\s+month|(billed|paid|charged|payable)\s+(every\s+)?month|monthly\s+(billing|payment|instal)")


def plan_period(plan: str | None, service_id: str | None = None) -> Period | None:
    """Billing period implied by the plan: a catalog plan or a word in the name ("yearly", "annual").
    None when the plan says nothing about the period."""
    if not plan or not plan.strip():
        return None
    from core.textutil import fold

    wanted = fold(plan).strip()
    if service_id:
        service = next((s for s in load_catalog() if s.id == service_id), None)
        for item in service.plans if service else []:
            if fold(item.name).strip() == wanted:
                return item.period
    if BILLED_MONTHLY.search(wanted):
        return "monthly"
    if YEARLY_WORDS.search(wanted):
        return "yearly"
    if MONTHLY_WORDS.search(wanted):
        return "monthly"
    return None
