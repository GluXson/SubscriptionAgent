"""Full-screen overlays: preparing (Ollama + models), start, restart."""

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
    """List of steps + overall progress bar + current-step bar. Refreshed every 0.3 s."""
    with ui.element("div").classes("overlay") as overlay:
        with ui.card().classes("prep-card w-[620px] max-w-[95vw] gap-3 p-6"):
            ui.label("Preparing").classes("text-xl font-semibold grad-text")
            ui.label("Checking the Ollama engine and models - downloading the missing ones. The first start may "
                     "take longer (a few GB), later ones a few seconds.").classes("text-sm muted wrap-text")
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
            continue_button = ui.button("Continue", icon="arrow_forward").props("unelevated no-caps").classes("grad")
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
            message.text = runtime.fatal + ". The application cannot run - details in logs/selfcheck.log."
            message.classes("text-red-400")
            return
        if runtime.state == State.READY and not runtime.warnings:
            finish()
        else:
            timer.deactivate()
            message.text = ("The language model is unavailable - the application will run on rules only."
                            if runtime.state != State.READY else "Some models are unavailable - "
                            "these features will be disabled.") if runtime.state != State.OFF else \
                "Model disabled in settings - the application runs on rules only."
            continue_button.set_visibility(True)

    timer = ui.timer(0.3, refresh)


def start_overlay(title: str, on_choice: Callable[[str], None]) -> ui.element:
    """on_choice("start") - full version, on_choice("demo") - demo version on sample data."""
    with ui.element("div").classes("overlay") as overlay:
        with ui.column().classes("items-center gap-4"):
            ui.image("/static/icon.png").classes("w-28 h-28")
            ui.label(title).classes("text-3xl font-semibold grad-text")
            ui.label("I'll find your subscriptions and show where you can save.").classes("muted")
            ui.button("Start", icon="play_arrow", on_click=lambda: on_choice("start")) \
                .props("unelevated no-caps size=lg").classes("grad px-14 mt-4")
            ui.button("Demo", icon="science", on_click=lambda: on_choice("demo")) \
                .props("outline no-caps color=yellow-6").classes("px-8") \
                .tooltip("The whole flow on sample data - without reading history or files from your computer")
    return overlay


def restart_overlay(on_choice: Callable[[str], None], demo: bool = False) -> ui.element:
    """Full version: "preferences" | "restart". Demo: "preferences" | "demo" (demo from scratch) | "real" (full version).
    Always also "cancel"."""
    with ui.element("div").classes("overlay") as overlay:
        with ui.column().classes("items-center gap-5"):
            ui.label("What next?").classes("text-2xl font-semibold grad-text")
            if demo:
                ui.label("You are in the demo version.").classes("muted -mt-3")
            with ui.row().classes("gap-4 justify-center"):
                if demo:
                    ui.button("Restart the demo from scratch", icon="restart_alt", on_click=lambda: on_choice("demo")) \
                        .props("outline no-caps size=lg color=yellow-6")
                    ui.button("Back to preferences (demo)", icon="tune", on_click=lambda: on_choice("preferences")) \
                        .props("unelevated no-caps size=lg").classes("grad")
                    ui.button("Switch to the full version", icon="play_arrow", on_click=lambda: on_choice("real")) \
                        .props("outline no-caps size=lg color=green")
                else:
                    ui.button("Back to the preferences stage", icon="tune", on_click=lambda: on_choice("preferences")) \
                        .props("unelevated no-caps size=lg").classes("grad")
                    ui.button("Start from scratch", icon="restart_alt", on_click=lambda: on_choice("restart")) \
                        .props("outline no-caps size=lg color=yellow-6")
            ui.button("Cancel", on_click=lambda: on_choice("cancel")).props("flat no-caps").classes("text-gray-400")
    return overlay
