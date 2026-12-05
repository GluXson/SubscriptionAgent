"""Katalog znanych uslug z config/services.toml."""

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
    """Domena rejestrowalna (heurystyka bez zewnetrznej listy sufiksow)."""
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
    """Najdluzsze dopasowanie domeny (one.google.com wygrywa z google.com)."""
    best: tuple[int, Service] | None = None
    for service in load_catalog():
        for domain in service.domains:
            if host_matches(host, domain) and (best is None or len(domain) > best[0]):
                best = (len(domain), service)
    return best[1] if best else None


def find_by_name(text: str) -> Service | None:
    lowered = text.casefold()
    for service in sorted(load_catalog(), key=lambda s: -len(s.name)):
        names = {service.name.casefold(), service.id.replace("_", " ").casefold()}
        names |= {d.split(".")[0] for d in service.domains if len(d.split(".")[0]) > 3}
        if any(name and name in lowered for name in names):
            return service
    return None


def usage_key(host: str) -> str:
    """Klucz agregacji: host z katalogu, jesli jest bardziej szczegolowy niz domena."""
    site = site_of(host)
    service = find_by_host(host)
    if service:
        for domain in service.domains:
            if host_matches(host, domain) and domain.count(".") > site.count("."):
                return domain
    return site


SUBSCRIPTION_PATH = re.compile(r"subscri|subskryp|abonament|membership|premium|billing|/plans?\b|pricing|cennik"
                               r"|/upgrade|/renew|odnow|/smart|unlimited|karnet|/pass\b")
YEARLY_WORDS = re.compile(r"rocz|\brok\b|\bannual|\byear|12\s*mies|\b12\s*m\b")
MONTHLY_WORDS = re.compile(r"miesi|\bmonth|/\s*mies|\bmies\b")
BILLED_MONTHLY = re.compile(r"co\s+miesiac|(platn|rozlicz|oplat|obciaz)\w*\s+(co\s+)?miesi|miesieczn\w*\s+(oplat|platn|rat)"
                            r"|billed\s+monthly|paid\s+monthly|monthly\s+(billing|payment)")


def plan_period(plan: str | None, service_id: str | None = None) -> Period | None:
    """Okres rozliczen wynikajacy z planu: plan z katalogu albo slowo w nazwie ("roczny", "annual").
    None, gdy plan nic nie mowi o okresie."""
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
