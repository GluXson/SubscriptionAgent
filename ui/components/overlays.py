"""Nakladki na caly ekran: przygotowanie (Ollama + modele), start, ponowne uruchomienie."""

from __future__ import annotations

from typing import Callable

from nicegui import ui

from llm.runtime import LocalRuntime, State

ICONS = {
    "pending": ("radio_button_unchecked", "text-gray-500"),
    "active": ("downloading", "text-yellow-400"),
    "done": ("check_circle", "text-green-400"),
    "failed": ("error", "text-red-400"),
    "skipped": ("remove_circle_outline", "text-gray-500"),
}


def preparing_overlay(runtime: LocalRuntime, on_done: Callable[[], None]) -> None:
    """Lista krokow + laczny pasek postepu + pasek biezacego kroku. Odswiezane co 0,3 s."""
    with ui.element("div").classes("overlay") as overlay:
        with ui.card().classes("prep-card w-[620px] max-w-[95vw] gap-3 p-6"):
            ui.label("Przygotowanie").classes("text-xl font-semibold grad-text")
            ui.label("Sprawdzam silnik Ollama i modele – brakujące pobieram. Pierwsze uruchomienie może "
                     "potrwać dłużej (kilka GB), kolejne kilka sekund.").classes("text-sm muted wrap-text")
            rows = []
            for step in runtime.steps:
                with ui.row().classes("w-full items-start gap-2 no-wrap"):
                    icon = ui.icon("radio_button_unchecked").classes("text-xl")
                    with ui.column().classes("gap-0 flex-1 min-w-0"):
                        ui.label(step.label).classes("text-sm wrap-text")
                        detail = ui.label("").classes("text-xs muted wrap-text")
                        bar = ui.linear_progress(value=0, show_value=False, size="4px").props("rounded") \
                            .classes("mt-1")
                        bar.set_visibility(False)
                rows.append((step, icon, detail, bar))
            ui.separator()
            with ui.row().classes("w-full items-center gap-3 no-wrap"):
                overall = ui.linear_progress(value=0, show_value=False, size="12px").props("rounded") \
                    .classes("flex-grow")
                percent = ui.label("0%").classes("text-sm w-12 text-right")
            message = ui.label("").classes("text-sm wrap-text")
            continue_button = ui.button("Kontynuuj", icon="arrow_forward").props("unelevated no-caps").classes("grad")
            continue_button.set_visibility(False)

    def finish() -> None:
        timer.deactivate()
        overlay.delete()
        on_done()

    continue_button.on_click(finish)

    def refresh() -> None:
        for step, icon, detail, bar in rows:
            name, color = ICONS.get(step.status, ICONS["pending"])
            icon.name = name
            icon.classes(replace=f"text-xl {color}")
            detail.text = step.detail
            detail.set_visibility(bool(step.detail))
            bar.set_visibility(step.status == "active" and step.progress is not None)
            if step.progress is not None:
                bar.value = step.progress
        overall.value = runtime.overall
        percent.text = f"{runtime.overall:.0%}"
        if not runtime.done:
            return
        if runtime.fatal:
            timer.deactivate()
            message.text = runtime.fatal + ". Aplikacja nie może działać – szczegóły w pliku logs/selfcheck.log."
            message.classes("text-red-400")
            return
        if runtime.state == State.READY and not runtime.warnings:
            finish()
        else:
            timer.deactivate()
            message.text = ("Model językowy jest niedostępny – aplikacja zadziała na samych regułach."
                            if runtime.state != State.READY else "Część modeli jest niedostępna – "
                            "te funkcje zostaną wyłączone.") if runtime.state != State.OFF else \
                "Model wyłączony w ustawieniach – aplikacja działa na samych regułach."
            continue_button.set_visibility(True)

    timer = ui.timer(0.3, refresh)


def start_overlay(title: str, on_choice: Callable[[str], None]) -> ui.element:
    """on_choice("start") - pelna wersja, on_choice("demo") - wersja demo na przykladowych danych."""
    with ui.element("div").classes("overlay") as overlay:
        with ui.column().classes("items-center gap-4"):
            ui.image("/static/icon.png").classes("w-28 h-28")
            ui.label(title).classes("text-3xl font-semibold grad-text")
            ui.label("Znajdę Twoje subskrypcje i pokażę, gdzie możesz zaoszczędzić.").classes("muted")
            ui.button("Start", icon="play_arrow", on_click=lambda: on_choice("start")) \
                .props("unelevated no-caps size=lg").classes("grad px-14 mt-4")
            ui.button("Demo", icon="science", on_click=lambda: on_choice("demo")) \
                .props("outline no-caps color=yellow-6").classes("px-8") \
                .tooltip("Cały przebieg na przykładowych danych – bez odczytu historii i plików z komputera")
    return overlay


def restart_overlay(on_choice: Callable[[str], None], demo: bool = False) -> ui.element:
    """Pelna wersja: "preferences" | "restart". Demo: "preferences" | "demo" (demo od zera) | "real" (pelna wersja).
    Zawsze tez "cancel"."""
    with ui.element("div").classes("overlay") as overlay:
        with ui.column().classes("items-center gap-5"):
            ui.label("Co dalej?").classes("text-2xl font-semibold grad-text")
            if demo:
                ui.label("Jesteś w wersji demo.").classes("muted -mt-3")
            with ui.row().classes("gap-4 justify-center"):
                if demo:
                    ui.button("Zacznij demo od zera", icon="restart_alt", on_click=lambda: on_choice("demo")) \
                        .props("outline no-caps size=lg color=yellow-6")
                    ui.button("Wróć do preferencji (demo)", icon="tune", on_click=lambda: on_choice("preferences")) \
                        .props("unelevated no-caps size=lg").classes("grad")
                    ui.button("Przejdź do pełnej wersji", icon="play_arrow", on_click=lambda: on_choice("real")) \
                        .props("outline no-caps size=lg color=green")
                else:
                    ui.button("Wróć do etapu preferencji", icon="tune", on_click=lambda: on_choice("preferences")) \
                        .props("unelevated no-caps size=lg").classes("grad")
                    ui.button("Zacznij od zera", icon="restart_alt", on_click=lambda: on_choice("restart")) \
                        .props("outline no-caps size=lg color=yellow-6")
            ui.button("Anuluj", on_click=lambda: on_choice("cancel")).props("flat no-caps").classes("text-gray-400")
    return overlay
