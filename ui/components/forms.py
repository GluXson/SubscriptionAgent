"""Interactive cards in the chat stream. Each function builds a card and calls `done(result)` exactly once."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from nicegui import ui

from core.catalog import plan_period
from core.models import Candidate, Subscription
from ui.components.money import money_input, parse_amount

PERIODS = {"monthly": "monthly", "yearly": "yearly"}


def lock(card) -> None:
    card.classes("opacity-60 pointer-events-none")


def checklist_card(candidates: list[Candidate], done: Callable[[list[Subscription]], None]) -> None:
    """Only 'do you pay' - amounts and plans are filled in later on the list."""
    checks = []
    with ui.card().classes("w-full") as card:
        ui.label("Tick the sites you pay for:").classes("font-semibold")
        for candidate in candidates:
            with ui.row().classes("items-center gap-2"):
                checks.append((candidate, ui.checkbox(candidate.name)))
                ui.label(f"{candidate.reason} · {candidate.visits} visits").classes("text-xs muted")

        def submit():
            chosen = [Subscription(
                name=c.name, price=None, contract=c.contract, service_id=c.service_id,
                site=c.key, source="history", confidence=0.9, usage=c.usage,
                notes=["Confirmed by you - fill in the plan and amount."],
            ) for c, check in checks if check.value]
            lock(card)
            done(chosen)

        with ui.row().classes("gap-2"):
            ui.button("Confirm", on_click=submit).props("unelevated no-caps").classes("grad")


def browser_choice_card(options: list, done: Callable[[tuple[str, str | None]], None]) -> None:
    """List of browsers for export: the default one is labelled "(default)", exactly one is selected.
    done(("export", name) | ("files", None) | ("skip", None))."""
    with ui.card().classes("w-full") as card:
        ui.label("Which browser should I get the history from?").classes("font-semibold")
        selected = next((o.name for o in options if o.selected), options[0].name)
        radio = ui.radio({o.name: o.label for o in options}, value=selected).props("color=green")

        def finish(action: str) -> None:
            lock(card)
            done((action, radio.value if action == "export" else None))

        with ui.row().classes("gap-2"):
            ui.button("Get history", on_click=lambda: finish("export")).props("unelevated no-caps").classes("grad")
            ui.button("Read from files (Chrome, Firefox, Opera…)", on_click=lambda: finish("files")) \
                .props("outline no-caps color=green")
            ui.button("Skip history", on_click=lambda: finish("skip")).props("flat no-caps")


def manual_dialog(prefill: list[Subscription] | None = None, note: str = "") -> ui.dialog:
    """Dialog: several subscriptions at once. `await dialog` returns a list (empty = skipped).
    prefill: prefilled rows (demo version), note: extra information below the title."""
    rows: list[dict] = []
    with ui.dialog().props("persistent") as dialog, ui.card().classes("w-[920px] max-w-[95vw] gap-2"):
        ui.label("Add subscriptions manually").classes("text-lg font-semibold grad-text")
        ui.label("Enter several at once. Empty rows are skipped.").classes("text-xs muted")
        if note:
            ui.label(note).classes("notice notice-info")
        container = ui.column().classes("w-full gap-1")

        def add_row(value: Subscription | None = None):
            with container:
                with ui.row().classes("items-center gap-2 no-wrap") as row:
                    entry = {
                        "row": row,
                        "name": ui.input("Service", value=value.name if value else "").classes("w-60"),
                        "plan": ui.input("Plan (optional)", value=(value.plan or "") if value else "")
                        .classes("w-48"),
                        "price": money_input(value.price if value else None, label="Amount", required=False)
                        .classes("w-32"),
                        "period": ui.select(PERIODS, value=value.period if value else "monthly",
                                            label="Billing period").classes("w-40"),
                    }

                    def on_plan(e, period=entry["period"]):
                        implied = plan_period(e.value)
                        if implied and implied != period.value:
                            period.value = implied

                    entry["plan"].on_value_change(on_plan)
                    ui.button(icon="close", on_click=lambda e=entry: remove_row(e)).props("flat round dense") \
                        .tooltip("Remove row")
                rows.append(entry)

        def remove_row(entry):
            entry["row"].delete()
            rows.remove(entry)

        def submit():
            result = []
            for entry in rows:
                name = (entry["name"].value or "").strip()
                if not name:
                    continue
                amount = parse_amount(entry["price"].value)
                if not amount or amount <= 0:
                    ui.notify(f"Enter the amount for: {name}", type="warning")
                    return
                result.append(Subscription(
                    name=name, price=amount,
                    period=entry["period"].value, plan=(entry["plan"].value or "").strip() or None,
                    source="user", confidence=1.0,
                ))
            dialog.submit(result)

        for value in prefill or [None]:
            add_row(value)
        with ui.row().classes("w-full gap-2 pt-2"):
            ui.button("Another item", icon="add", on_click=lambda: add_row()).props("flat no-caps color=green")
            ui.space()
            ui.button("Skip", on_click=lambda: dialog.submit([])).props("outline no-caps color=grey-5")
            ui.button("Add", icon="playlist_add", on_click=submit).props("unelevated no-caps").classes("grad")
    dialog.open()
    return dialog


def upload_card(save: Callable[[str, bytes], Path], done: Callable[[list[Path]], None]) -> None:
    saved: list[Path] = []
    with ui.card().classes("w-full") as card:
        ui.label("Upload PDF invoices, photos or screenshots (also from your phone and Messenger).") \
            .classes("font-semibold")
        ui.label("Supported: PDF, JPG, PNG, HEIC, WEBP. You can select several files at once.") \
            .classes("text-xs muted")
        info = ui.label("").classes("text-sm muted")

        async def on_upload(e):
            saved.append(save(e.file.name, await e.file.read()))
            info.text = "Wgrane: " + ", ".join(p.name.split("_", 2)[-1] for p in saved)
            read_button.text = f"Read ({len(saved)})"
            read_button.enable()

        ui.upload(on_upload=on_upload, multiple=True, auto_upload=True) \
            .props('accept=".pdf,.png,.jpg,.jpeg,.heic,.heif,.webp"').classes("w-full")

        def finish(result):
            lock(card)
            done(result)

        with ui.row().classes("gap-2"):
            read_button = ui.button("Read", icon="document_scanner", on_click=lambda: finish(list(saved))) \
                .props("unelevated no-caps").classes("grad")
            read_button.disable()
            ui.button("Skip", on_click=lambda: finish([])).props("outline no-caps color=grey-5")


def demo_upload_card(file_name: str, pages: list[Path], done: Callable[[list[str]], None]) -> None:
    """Demo version: an upload card with a sample file already attached and a page preview
    (clicking a page enlarges it). done([file name]) after "Read"."""
    with ui.card().classes("w-full") as card:
        ui.label("Upload PDF invoices, photos or screenshots (also from your phone and Messenger).") \
            .classes("font-semibold")
        ui.label("Demo version: I attached a sample bank statement (mock) - a scan, September-November 2026.") \
            .classes("text-xs muted")
        if pages:
            with ui.row().classes("gap-3 py-1"):
                for number, page in enumerate(pages, start=1):
                    with ui.column().classes("items-center gap-1"):
                        ui.image(page).classes("w-36 rounded cursor-pointer border border-gray-600") \
                            .on("click", lambda p=page, n=number: _page_preview(p, n, len(pages))) \
                            .tooltip("Click to enlarge")
                        ui.label(f"page {number}").classes("text-[11px] muted")
        with ui.row().classes("items-center gap-2"):
            ui.icon("picture_as_pdf").classes("text-red-400 text-xl")
            ui.label(f"Wgrane: {file_name}").classes("text-sm")

        def finish():
            lock(card)
            done([file_name])

        ui.button("Read (1)", icon="document_scanner", on_click=finish).props("unelevated no-caps").classes("grad")


def _page_preview(page: Path, number: int, total: int) -> None:
    with ui.dialog() as dialog, ui.card().classes("w-[820px] max-w-[95vw] gap-2"):
        with ui.row().classes("w-full items-center"):
            ui.label(f"Statement - page {number}/{total}").classes("font-semibold")
            ui.space()
            ui.button(icon="close", on_click=dialog.close).props("flat round dense")
        ui.image(page).classes("w-full rounded")
    dialog.on("hide", dialog.delete)
    dialog.open()


def sliders_card(questions, levels: list[str], done: Callable[[dict[str, float]], None],
                 title: str = "Set what I should pay attention to") -> None:
    """Each slider has 5 positions: -1, -0.5, 0 (neutral), +0.5, +1."""
    sliders = {}
    steps = len(levels) // 2
    with ui.card().classes("w-full gap-4") as card:
        ui.label(title).classes("font-semibold")
        for question in questions:
            with ui.column().classes("w-full gap-0"):
                ui.label(question.question).classes("text-sm font-medium")
                ui.label(question.help).classes("text-xs muted")
                with ui.row().classes("w-full items-start gap-6 no-wrap"):
                    with ui.column().classes("flex-grow gap-0"):
                        slider = ui.slider(min=-steps, max=steps, step=1, value=round(question.default * steps)) \
                            .classes("w-full").props("color=green :markers=1 snap")
                        with ui.element("div").classes("relative w-full h-4 text-[11px] muted"):
                            for i, level in enumerate(levels):
                                position = i * 100 / (len(levels) - 1)
                                shift = "0%" if i == 0 else "-100%" if i == len(levels) - 1 else "-50%"
                                ui.label(level).classes("absolute whitespace-nowrap") \
                                    .style(f"left:{position}%; transform:translateX({shift})")
                    current = ui.label(levels[slider.value + steps]).classes("w-32 text-sm text-green-400 pt-1")
                    slider.on_value_change(lambda e, label=current: label.set_text(levels[int(e.value) + steps]))
                sliders[question.key] = slider

        def submit():
            lock(card)
            done({key: slider.value / steps for key, slider in sliders.items()})

        ui.button("Confirm", on_click=submit).props("unelevated no-caps").classes("grad")
