"""Wspolne schematy danych. Toole wymieniaja sie wylacznie tymi obiektami."""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

Period = Literal["monthly", "yearly"]
Contract = Literal["monthly", "annual", "annual_with_penalty", "unknown"]
Source = Literal["catalog", "user", "invoice", "history"]
Strategy = Literal["balanced", "thrifty"]

CENT = Decimal("0.01")


def money(value: Decimal | float | int | str) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


class Visit(BaseModel):
    model_config = ConfigDict(frozen=True)

    host: str
    path: str = "/"
    ts: datetime
    browser: str = ""


class DomainUsage(BaseModel):
    key: str
    hosts: list[str]
    visits: int
    active_days: int
    first_seen: datetime
    last_seen: datetime
    days_since_last_use: int
    visits_90: int
    active_days_90: int
    trend: float
    months: dict[str, int]
    billing_paths: list[str]
    rare: bool
    sample_paths: list[str] = Field(default_factory=list)
    subscription_paths: list[str] = Field(default_factory=list)


class UsageSummary(BaseModel):
    last_used: date | None = None
    days_since_last_use: int | None = None
    active_days_90: int | None = None
    trend: float | None = None
    months: dict[str, int] = Field(default_factory=dict)

    @classmethod
    def from_usage(cls, usage: DomainUsage) -> UsageSummary:
        return cls(
            last_used=usage.last_seen.date(),
            days_since_last_use=usage.days_since_last_use,
            active_days_90=usage.active_days_90,
            trend=usage.trend,
            months=usage.months,
        )


class Plan(BaseModel):
    """Plan z katalogu. price=None: cena nieznana (uzytkownik ja wpisuje). contract: umowa tego planu
    (np. "roczny, platny co miesiac" = okres monthly + umowa annual_with_penalty)."""

    name: str
    price: Decimal | None = None
    period: Period = "monthly"
    currency: str = "PLN"
    contract: Contract | None = None


class Subscription(BaseModel):
    name: str
    price: Decimal | None = Field(default=None, ge=0)
    period: Period = "monthly"
    currency: str = "PLN"
    plan: str | None = None
    contract: Contract = "unknown"
    service_id: str | None = None
    site: str | None = None
    source: Source = "user"
    confidence: float = 1.0
    usage: UsageSummary | None = None
    keep: bool = False
    notes: list[str] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def monthly_price(self) -> Decimal | None:
        if self.price is None:
            return None
        return money(self.price if self.period == "monthly" else self.price / 12)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def yearly_price(self) -> Decimal | None:
        if self.price is None:
            return None
        return money(self.price * 12 if self.period == "monthly" else self.price)

    @property
    def complete(self) -> bool:
        return self.price is not None and self.price > 0 and bool(self.name.strip())


class Candidate(BaseModel):
    """Domena, przy ktorej nie wiadomo, czy uzytkownik placi - trafia do checklisty."""

    key: str
    name: str
    reason: str
    service_id: str | None = None
    contract: Contract = "unknown"
    plans: list[Plan] = Field(default_factory=list)
    visits: int = 0
    usage: UsageSummary = Field(default_factory=UsageSummary)


class Detection(BaseModel):
    confirmed: list[Subscription] = Field(default_factory=list)
    uncertain: list[Candidate] = Field(default_factory=list)
    ignored: int = 0
    llm_classified: int = 0
    notes: list[str] = Field(default_factory=list)


class Weights(BaseModel):
    """Skladowe "wyniku zachowania" uslugi: wartosc do ceny (glowna), uzywanie (drugorzedne), cena."""

    value: float = 0.55
    usage: float = 0.3
    price: float = 0.15


class Preferences(BaseModel):
    """Jak decydowac. Bez kwoty celu: decyzja opiera sie na wartosci do ceny, uzywaniu i dublowaniu.

    cut_threshold: usluga z wynikiem zachowania ponizej progu trafia do rezygnacji (wariant zrownowazony);
    dedupe (-1..1): jak stanowczo usuwac uslugi, ktore sie dubluja (zostaje najlepsza z grupy);
    answers: odpowiedzi z suwakow (klucze wskaznikow z preference_questions).
    """

    keep: list[str] = Field(default_factory=list)
    avoid_penalties: bool = True
    weights: Weights = Field(default_factory=Weights)
    cut_threshold: float = 0.35
    dedupe: float = 0.5
    answers: dict[str, float] = Field(default_factory=dict)
    raw_text: str = ""


class TermField(BaseModel):
    value: str
    quote: str


class Terms(BaseModel):
    subscription: str
    source: str
    method: Literal["llm", "rules"]
    notice_period: TermField | None = None
    notice_days: int | None = None
    penalty: TermField | None = None
    has_penalty: bool | None = None
    refund: TermField | None = None
    auto_renewal: TermField | None = None
    renews_automatically: bool | None = None
    cancel_method: TermField | None = None


class ScoredSubscription(BaseModel):
    """keep_score 0..1: im wyzszy, tym bardziej warto zostawic. value: ocena modelu 1-5 (wartosc do ceny)."""

    subscription: Subscription
    keep_score: float
    components: dict[str, float]
    eligible: bool
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    terms: Terms | None = None
    value: int | None = None
    value_reason: str = ""
    does: str = ""


class Decision(BaseModel):
    name: str
    action: Literal["cancel", "keep"]
    reason: str
    monthly_price: Decimal | None = None


class OverlapGroup(BaseModel):
    """Uslugi, ktore sie dubluja (ta sama potrzeba, np. "seriale i filmy") - ocena modelu."""

    need: str
    kept: list[str]
    cancelled: list[str]
    reason: str
    stats: dict[str, str] = Field(default_factory=dict)


class Selection(BaseModel):
    strategy: Strategy
    title: str
    cancel: list[str]
    keep: list[str]
    monthly_savings: Decimal
    yearly_savings: Decimal
    decisions: list[Decision] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    groups: list[OverlapGroup] = Field(default_factory=list)


class Verification(BaseModel):
    ok: bool | None = None
    issues: list[str] = Field(default_factory=list)
    checks: list[str] = Field(default_factory=list)


class Variant(BaseModel):
    selection: Selection
    explanation: str = ""
    explanation_source: Literal["llm", "template", ""] = ""
    verification: Verification | None = None


class ReportRow(BaseModel):
    name: str
    plan: str | None
    monthly_price: Decimal | None
    yearly_price: Decimal | None
    currency: str
    last_used: date | None
    days_since_last_use: int | None
    source: Source
    confidence: float


class Report(BaseModel):
    rows: list[ReportRow]
    total_monthly: Decimal
    total_yearly: Decimal
    currency: str = "PLN"
    missing_prices: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
