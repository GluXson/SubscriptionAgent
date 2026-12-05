"""Interaktywne karty w strumieniu czatu. Kazda funkcja buduje karte i wywoluje `done(wynik)` dokladnie raz."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from nicegui import ui

from core.catalog import plan_period
from core.models import Candidate, Subscription
from ui.components.money import money_input, parse_amount

PERIODS = {"monthly": "miesięcznie", "yearly": "rocznie"}


def lock(card) -> None:
    card.classes("opacity-60 pointer-events-none")


def checklist_card(candidates: list[Candidate], done: Callable[[list[Subscription]], None]) -> None:
    """Tylko 'czy placisz' - kwoty i plany uzupelnia sie potem na liscie."""
    checks = []
    with ui.card().classes("w-full") as card:
        ui.label("Zaznacz strony, za które płacisz:").classes("font-semibold")
        for candidate in candidates:
            with ui.row().classes("items-center gap-2"):
                checks.append((candidate, ui.checkbox(candidate.name)))
                ui.label(f"{candidate.reason} · {candidate.visits} wizyt").classes("text-xs muted")

        def submit():
            chosen = [Subscription(
                name=c.name, price=None, contract=c.contract, service_id=c.service_id,
                site=c.key, source="history", confidence=0.9, usage=c.usage,
                notes=["Potwierdzona przez Ciebie – uzupełnij plan i kwotę."],
            ) for c, check in checks if check.value]
            lock(card)
            done(chosen)

        with ui.row().classes("gap-2"):
            ui.button("Zatwierdź", on_click=submit).props("unelevated no-caps").classes("grad")


def browser_choice_card(options: list, done: Callable[[tuple[str, str | None]], None]) -> None:
    """Lista przegladarek do eksportu: domyslna podpisana "(domyślna)", zaznaczona jest dokladnie jedna.
    done(("export", nazwa) | ("files", None) | ("skip", None))."""
    with ui.card().classes("w-full") as card:
        ui.label("Z której przeglądarki pobrać historię?").classes("font-semibold")
        selected = next((o.name for o in options if o.selected), options[0].name)
        radio = ui.radio({o.name: o.label for o in options}, value=selected).props("color=green")

        def finish(action: str) -> None:
            lock(card)
            done((action, radio.value if action == "export" else None))

        with ui.row().classes("gap-2"):
            ui.button("Pobierz historię", on_click=lambda: finish("export")).props("unelevated no-caps").classes("grad")
            ui.button("Odczytaj z plików (Chrome, Firefox, Opera…)", on_click=lambda: finish("files")) \
                .props("outline no-caps color=green")
            ui.button("Pomiń historię", on_click=lambda: finish("skip")).props("flat no-caps")


def manual_dialog() -> ui.dialog:
    """Okno dialogowe: kilka subskrypcji naraz. `await dialog` zwraca liste (pusta = pominieto)."""
    rows: list[dict] = []
    with ui.dialog().props("persistent") as dialog, ui.card().classes("w-[920px] max-w-[95vw] gap-2"):
        ui.label("Dodaj subskrypcje ręcznie").classes("text-lg font-semibold grad-text")
        ui.label("Wpisz kilka naraz. Puste wiersze są pomijane.").classes("text-xs muted")
        container = ui.column().classes("w-full gap-1")

        def add_row():
            with container:
                with ui.row().classes("items-center gap-2 no-wrap") as row:
                    entry = {
                        "row": row,
                        "name": ui.input("Usługa").classes("w-60"),
                        "plan": ui.input("Plan (opcjonalnie)").classes("w-48"),
                        "price": money_input(label="Kwota", required=False).classes("w-32"),
                        "period": ui.select(PERIODS, value="monthly", label="Okres rozliczeń").classes("w-40"),
                    }

                    def on_plan(e, period=entry["period"]):
                        implied = plan_period(e.value)
                        if implied and implied != period.value:
                            period.value = implied

                    entry["plan"].on_value_change(on_plan)
                    ui.button(icon="close", on_click=lambda e=entry: remove_row(e)).props("flat round dense") \
                        .tooltip("Usuń wiersz")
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
                    ui.notify(f"Podaj kwotę dla: {name}", type="warning")
                    return
                result.append(Subscription(
                    name=name, price=amount,
                    period=entry["period"].value, plan=(entry["plan"].value or "").strip() or None,
                    source="user", confidence=1.0,
                ))
            dialog.submit(result)

        add_row()
        with ui.row().classes("w-full gap-2 pt-2"):
            ui.button("Kolejna pozycja", icon="add", on_click=add_row).props("flat no-caps color=green")
            ui.space()
            ui.button("Pomiń", on_click=lambda: dialog.submit([])).props("outline no-caps color=grey-5")
            ui.button("Dodaj", icon="playlist_add", on_click=submit).props("unelevated no-caps").classes("grad")
    dialog.open()
    return dialog


def upload_card(save: Callable[[str, bytes], Path], done: Callable[[list[Path]], None]) -> None:
    saved: list[Path] = []
    with ui.card().classes("w-full") as card:
        ui.label("Wgraj faktury PDF, zdjęcia lub zrzuty ekranu (także z telefonu i Messengera).") \
            .classes("font-semibold")
        ui.label("Obsługiwane: PDF, JPG, PNG, HEIC, WEBP. Możesz wybrać kilka plików naraz.") \
            .classes("text-xs muted")
        info = ui.label("").classes("text-sm muted")

        async def on_upload(e):
            saved.append(save(e.file.name, await e.file.read()))
            info.text = "Wgrane: " + ", ".join(p.name.split("_", 2)[-1] for p in saved)
            read_button.text = f"Odczytaj ({len(saved)})"
            read_button.enable()

        ui.upload(on_upload=on_upload, multiple=True, auto_upload=True) \
            .props('accept=".pdf,.png,.jpg,.jpeg,.heic,.heif,.webp"').classes("w-full")

        def finish(result):
            lock(card)
            done(result)

        with ui.row().classes("gap-2"):
            read_button = ui.button("Odczytaj", icon="document_scanner", on_click=lambda: finish(list(saved))) \
                .props("unelevated no-caps").classes("grad")
            read_button.disable()
            ui.button("Pomiń", on_click=lambda: finish([])).props("outline no-caps color=grey-5")


def sliders_card(questions, levels: list[str], done: Callable[[dict[str, float]], None]) -> None:
    """Kazdy suwak ma 5 pozycji: -1, -0,5, 0 (obojetne), +0,5, +1."""
    sliders = {}
    steps = len(levels) // 2
    with ui.card().classes("w-full gap-4") as card:
        ui.label("Ustaw, na co mam zwracać uwagę").classes("font-semibold")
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

        ui.button("Zatwierdź", on_click=submit).props("unelevated no-caps").classes("grad")
