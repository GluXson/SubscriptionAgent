"""Karty wyswietlane w strumieniu czatu: zestawienie i warianty."""

from __future__ import annotations

from nicegui import ui

from core.models import Report, Variant
from ui.components.texts import days_ago, pln


def report_card(report: Report) -> None:
    columns = [
        {"name": "name", "label": "Usługa", "field": "name", "align": "left"},
        {"name": "plan", "label": "Plan", "field": "plan", "align": "left"},
        {"name": "monthly", "label": "Miesięcznie", "field": "monthly", "align": "right"},
        {"name": "yearly", "label": "Rocznie", "field": "yearly", "align": "right"},
        {"name": "last", "label": "Ostatnie użycie", "field": "last", "align": "left"},
    ]
    rows = []
    for i, row in enumerate(report.rows):
        last = days_ago(row.days_since_last_use)
        rows.append({
            "id": i, "name": row.name, "plan": row.plan or "–",
            "monthly": pln(row.monthly_price) if row.monthly_price is not None else "–",
            "yearly": pln(row.yearly_price) if row.yearly_price is not None else "–",
            "last": last,
        })
    with ui.card().classes("w-full"):
        ui.label("Twoje subskrypcje").classes("text-base font-semibold")
        ui.table(columns=columns, rows=rows, row_key="id").props("flat dense").classes("w-full")
        with ui.row().classes("w-full justify-end gap-6 text-sm text-green-400"):
            ui.label(f"Razem miesięcznie: {pln(report.total_monthly)}").classes("font-semibold")
            ui.label(f"Rocznie: {pln(report.total_yearly)}").classes("font-semibold")
        for note in report.notes:
            ui.label(note).classes("text-xs muted")


def _decision_rows(decisions, action: str) -> None:
    icon, color = ("cancel", "text-red-400") if action == "cancel" else ("check_circle", "text-green-400")
    rows = [d for d in decisions if d.action == action]
    if not rows:
        ui.label("–").classes("text-sm muted")
    for decision in rows:
        with ui.row().classes("w-full items-start gap-2 no-wrap"):
            ui.icon(icon).classes(f"{color} text-base mt-0.5")
            with ui.column().classes("gap-0 min-w-0"):
                with ui.row().classes("items-baseline gap-2"):
                    ui.label(decision.name).classes("text-sm font-semibold")
                    if decision.monthly_price is not None:
                        ui.label(f"{pln(decision.monthly_price)} / mies.").classes("text-xs muted")
                ui.label(decision.reason).classes("text-xs muted wrap-text")


def variant_card(variant: Variant, index: int, total: int) -> None:
    """Wariant jako plaska lista: co usunac i co zostawic (z cala lista uslug), przy kazdej - dlaczego."""
    selection = variant.selection
    with ui.card().classes("w-full h-full"):
        ui.label(f"Wariant {index + 1}: {selection.title}").classes("text-base font-semibold grad-text")
        ui.label("Usuń").classes("text-sm font-semibold text-red-400")
        _decision_rows(selection.decisions, "cancel")
        ui.label("Zostaw").classes("text-sm font-semibold text-green-400 mt-2")
        _decision_rows(selection.decisions, "keep")
        ui.label(f"Oszczędność: {pln(selection.monthly_savings)} / mies. ({pln(selection.yearly_savings)} / rok)") \
            .classes("font-semibold mt-2")
        if variant.explanation:
            ui.markdown(variant.explanation).classes("text-sm")
        verification = variant.verification
        if verification is not None:
            if variant.explanation_source == "llm" and verification.ok:
                ui.badge("uzasadnienie zweryfikowane", color="green").props("outline")
            elif verification.issues:
                with ui.expansion("Tekst modelu odrzucony przez weryfikację – pokazano wersję z faktów").classes("text-xs"):
                    for issue in verification.issues:
                        ui.label(f"• {issue}").classes("text-xs")
        for note in selection.notes:
            ui.label(note).classes("text-xs muted")
