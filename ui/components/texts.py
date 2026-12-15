"""Presentation texts assembled from data (no business logic)."""

from __future__ import annotations


def pln(value) -> str:
    return f"{value:,.2f} PLN"


def days_ago(days: int | None) -> str:
    if days is None:
        return "–"
    if days == 0:
        return "today"
    return "1 day ago" if days == 1 else f"{days} dni temu"
