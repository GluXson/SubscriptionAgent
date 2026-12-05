"""Teksty prezentacyjne skladane z danych (bez logiki biznesowej)."""

from __future__ import annotations


def pln(value) -> str:
    return f"{value:,.2f} zł".replace(",", " ").replace(".", ",")


def days_ago(days: int | None) -> str:
    if days is None:
        return "–"
    if days == 0:
        return "dziś"
    return "1 dzień temu" if days == 1 else f"{days} dni temu"
