"""Zestawienie subskrypcji: koszt miesieczny, roczny i ostatnie uzycie."""

from __future__ import annotations

from pydantic import BaseModel

from core.models import Report, ReportRow, Subscription, money

NAME = "report"
LABEL = "Przygotowanie zestawienia"
CRITICAL = True


class Input(BaseModel):
    subscriptions: list[Subscription]


Output = Report


def run(inp: Input) -> Report:
    rows = []
    notes = []
    total_monthly = money(0)
    total_yearly = money(0)
    missing = []
    for sub in sorted(inp.subscriptions, key=lambda s: s.monthly_price or 0, reverse=True):
        usage = sub.usage
        rows.append(ReportRow(
            name=sub.name,
            plan=sub.plan,
            monthly_price=sub.monthly_price,
            yearly_price=sub.yearly_price,
            currency=sub.currency,
            last_used=usage.last_used if usage else None,
            days_since_last_use=usage.days_since_last_use if usage else None,
            source=sub.source,
            confidence=sub.confidence,
        ))
        if sub.price is None:
            missing.append(sub.name)
        elif sub.currency == "PLN":
            total_monthly += sub.monthly_price
            total_yearly += sub.yearly_price
        else:
            notes.append(f"{sub.name}: cena w {sub.currency} – nie wliczona do sumy w PLN.")
    if any(row.last_used is None for row in rows):
        notes.append("Brak daty ostatniego użycia oznacza, że usługa nie wystąpiła w historii przeglądarki.")
    if missing:
        notes.append("Uzupełnij kwotę dla: " + ", ".join(missing) + ".")
    return Report(rows=rows, total_monthly=money(total_monthly), total_yearly=money(total_yearly),
                  missing_prices=missing, notes=notes)
