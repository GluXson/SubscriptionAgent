"""Cards shown in the chat stream: summary and variants."""

from __future__ import annotations

from nicegui import ui

from core.models import Report, Variant
from ui.components.texts import days_ago, pln


def report_card(report: Report) -> None:
    columns = [
        {"name": "name", "label": "Service", "field": "name", "align": "left"},
        {"name": "plan", "label": "Plan", "field": "plan", "align": "left"},
        {"name": "monthly", "label": "Monthly", "field": "monthly", "align": "right"},
        {"name": "yearly", "label": "Yearly", "field": "yearly", "align": "right"},
        {"name": "last", "label": "Last used", "field": "last", "align": "left"},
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
        ui.label("Your subscriptions").classes("text-base font-semibold")
        ui.table(columns=columns, rows=rows, row_key="id").props("flat dense").classes("w-full")
        with ui.row().classes("w-full justify-end gap-6 text-sm text-green-400"):
            ui.label(f"Total per month: {pln(report.total_monthly)}").classes("font-semibold")
            ui.label(f"Yearly: {pln(report.total_yearly)}").classes("font-semibold")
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
                        ui.label(f"{pln(decision.monthly_price)} / month").classes("text-xs muted")
                ui.label(decision.reason).classes("text-xs muted wrap-text")


def variant_card(variant: Variant, index: int, total: int) -> None:
    """A variant as a flat list: what to remove and what to keep (with the whole service list), each with a reason."""
    selection = variant.selection
    with ui.card().classes("w-full h-full"):
        agent = selection.strategy.startswith("scenario")
        ui.label(f"{'Scenario' if agent else 'Variant'} {index + 1}: {selection.title}").classes("text-base font-semibold grad-text")
        if agent and variant.explanation:
            ui.markdown(f"**Why:** {variant.explanation}").classes("text-sm")
        ui.label("Remove").classes("text-sm font-semibold text-red-400")
        _decision_rows(selection.decisions, "cancel")
        ui.label("Keep").classes("text-sm font-semibold text-green-400 mt-2")
        _decision_rows(selection.decisions, "keep")
        ui.label(f"Savings: {pln(selection.monthly_savings)} / month ({pln(selection.yearly_savings)} / year)") \
            .classes("font-semibold mt-2")
        if variant.explanation and not agent:
            ui.markdown(variant.explanation).classes("text-sm")
        verification = variant.verification
        if verification is not None:
            if variant.explanation_source == "llm" and verification.ok:
                ui.badge("explanation verified", color="green").props("outline")
            if verification.checks and verification.ok:
                with ui.expansion("Checked by Python").classes("text-xs"):
                    for check in verification.checks:
                        ui.label(f"✓ {check}").classes("text-xs")
            elif verification.issues:
                with ui.expansion("Review notes - the agent could not fix these" if agent else
                                  "The model's text was rejected by verification - the fact-based version is shown").classes("text-xs"):
                    for issue in verification.issues:
                        ui.label(f"• {issue}").classes("text-xs")
        for note in selection.notes:
            if not note.startswith("Review: "):
                ui.label(note).classes("text-xs muted")
