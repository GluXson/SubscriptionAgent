"""Chat API for main.py: every method shows something in the window, and async methods wait for the user.

    await chat.preparing(runtime)            -> preparing screen (Ollama + models) with a progress bar
    await chat.start_screen(title)           -> Start / Demo screen ('start' or 'demo')
    await chat.choose("Question?", {...})    -> code of the chosen answer
    await chat.subscription_list(...)        -> editable summary
    chat.table(report), chat.variants(variants)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

from nicegui import ui

from core.models import Candidate, Report, Subscription, Variant
from llm.activity import ACTIVITY
from llm.runtime import LocalRuntime, State
from tools.hooks.progress import ProgressEvent
from ui import theme
from ui.components import cards, forms, overlays
from ui.components.list_editor import ListEditor

BOT = "Assistant"


@dataclass
class Reply:
    text: str
    quick: str | None = None


@dataclass
class ListAction:
    action: Literal["next", "text"]
    subscriptions: list[Subscription]
    text: str = ""


class Chat:
    def __init__(self, title: str, menu: dict[str, Callable[[], Any]]):
        self._future: asyncio.Future | None = None
        self._loop = asyncio.get_running_loop()
        self.client = ui.context.client

        theme.apply()
        ui.page_title(title)
        with ui.header().classes("app-header items-center px-4 py-2"):
            ui.image("/static/icon.png").classes("w-8 h-8")
            ui.label(title).classes("text-lg font-semibold grad-text")
            self._demo_chip = ui.chip("Demo mode - sample data", icon="science") \
                .props("outline dense color=yellow-6").classes("text-xs")
            self._demo_chip.set_visibility(False)
            ui.space()
            with ui.chip("Modele", icon="memory").props("outline color=grey-5 clickable") as self.model_chip:
                with ui.tooltip().props('anchor="bottom end" self="top end" :offset="[0, 8]"') \
                        .classes("text-sm").style(f"background:{theme.CARD}; border:1px solid #3a3f45; "
                                                  "min-width:340px; padding:12px 14px"):
                    self._models_box = ui.column().classes("gap-1")
            with ui.button(icon="more_vert").props("flat round color=grey-4"):
                with ui.menu():
                    for label, action in menu.items():
                        ui.menu_item(label, on_click=action)

        self.stream = ui.column().classes("w-full max-w-6xl mx-auto gap-3 px-4 pt-4 pb-40")

        with ui.footer().classes("py-2").style(f"background:{theme.PAGE}; border-top:1px solid #3a3f45"):
            with ui.column().classes("w-full max-w-6xl mx-auto gap-1 px-4"):
                with ui.row().classes("items-center gap-2 text-sm muted") as self._status_row:
                    ui.spinner(size="sm", color="green")
                    self._status = ui.label("")
                    self._progress = ui.linear_progress(show_value=False).classes("w-40").props("rounded")
                    self._thinking = ui.label("").classes("thinking")
                self._status_row.set_visibility(False)
                self._status_text = ""
                with ui.row().classes("w-full items-center gap-2 no-wrap"):
                    self._input = ui.input(placeholder="").props("outlined dense rounded").classes("flex-grow")
                    with self._input.add_slot("prepend"):
                        self._lock_icon = ui.icon("lock").classes("text-base text-gray-500")
                    self._input.on("keydown.enter", self._send)
                    self._send_button = ui.button(icon="send", on_click=self._send) \
                        .props("round unelevated").classes("grad")
        self._enable_input(False)
        ui.timer(0.5, self._tick)

    def _scroll(self) -> None:
        self.client.run_javascript("window.scrollTo({top: document.body.scrollHeight, behavior: 'smooth'})")

    def say(self, text: str) -> None:
        with self.stream:
            with ui.chat_message(name=BOT, sent=False).classes("max-w-[85%]"):
                ui.markdown(text)
        self._scroll()

    def user_says(self, text: str) -> None:
        with self.stream:
            ui.chat_message(text, sent=True).classes("self-end max-w-[70%]")
        self._scroll()

    def notice(self, text: str, kind: Literal["info", "warning", "error"] = "info") -> None:
        with self.stream:
            ui.label(text).classes(f"notice notice-{kind}")
        self._scroll()

    def error(self, text: str) -> None:
        self.notice(text, "error")

    def details(self, summary: str, title: str, text: str) -> None:
        """Short information + expandable details (e.g. a diagnostic report) with a 'Copy' button."""
        with self.stream:
            with ui.column().classes("w-full max-w-[85%] gap-1"):
                ui.label(summary).classes("notice notice-warning")
                with ui.expansion(title, icon="description").classes("w-full details-box").props("dense"):
                    ui.label(text).classes("details-text")
                    ui.button("Copy", icon="content_copy",
                              on_click=lambda: (ui.clipboard.write(text), ui.notify("Skopiowano"))) \
                        .props("flat dense no-caps color=green")
        self._scroll()

    def agent_panel(self, title: str):
        """One expandable list for the whole agent run (ui/components/agent_panel.py)."""
        from ui.components.agent_panel import AgentPanel

        self.status(None)
        with self.stream:
            panel = AgentPanel(title)
        self._scroll()
        return panel

    def changes_bar(self, summary: str, items: list[str], warnings: list[str] | None = None) -> None:
        """One yellow bar with a summary and an expandable list of changes (e.g. after uploading invoices)."""
        with self.stream:
            with ui.expansion(summary, icon="published_with_changes").classes("w-full max-w-[85%] changes-bar") \
                    .props("dense expand-icon-class=text-yellow-300"):
                for item in items:
                    with ui.row().classes("items-start gap-2 no-wrap"):
                        ui.icon("chevron_right").classes("text-yellow-300 text-sm mt-0.5")
                        ui.label(item).classes("text-sm wrap-text")
                for warning in warnings or []:
                    with ui.row().classes("items-start gap-2 no-wrap"):
                        ui.icon("warning_amber").classes("text-yellow-300 text-sm mt-0.5")
                        ui.label(warning).classes("text-sm wrap-text")
        self._scroll()

    def status(self, text: str | None, progress: float | None = None) -> None:
        self._status_text = text or ""
        self._status.text = self._status_text
        self._progress.set_visibility(bool(text) and progress is not None)
        if progress is not None:
            self._progress.value = progress
        self._tick()

    def _tick(self) -> None:
        """When the model works for longer than a moment: 'Model is thinking… 12 s' (so it is visible that something is happening)."""
        busy = ACTIVITY.current()
        if busy and busy[1] >= 1.0:
            label, seconds = busy
            self._thinking.text = f"{label} - model is thinking… {seconds:.0f} s"
        else:
            self._thinking.text = ""
        self._status.set_visibility(bool(self._status_text))
        self._thinking.set_visibility(bool(self._thinking.text))
        self._status_row.set_visibility(bool(self._status_text or self._thinking.text))

    def on_progress(self, event: ProgressEvent) -> None:
        """Called from the tool thread - we hand it over to the UI loop."""
        def apply() -> None:
            if event.state == "start":
                self.status(f"{event.label}…")
            elif event.state == "info" and event.detail:
                self.status(event.detail)
        self._loop.call_soon_threadsafe(apply)

    def attach_runtime(self, runtime: LocalRuntime, monitor=None) -> None:
        """'Models' panel: the role and state of each model + RAM, GPU and CPU usage (on hover)."""
        roles = (("model", "Pipeline and MCP tools (fast)"), ("agent_model", "Agent loop (planning)"),
                 ("vision_model", "Reading photos and invoices (OCR)"),
                 ("embed_model", "Search in terms of service"))
        status_text = {"done": "ready", "active": "downloading…", "pending": "waiting", "failed": "unavailable",
                       "skipped": "skipped"}

        def percent(value) -> str:
            return f"{value:.0f}%" if value is not None else "no data"

        def refresh() -> None:
            snap = monitor.snapshot if monitor else None
            color = {State.READY: "green", State.FAILED: "orange", State.OFF: "grey-5"}.get(runtime.state, "yellow-6")
            self.model_chip.props(f"color={color}")
            self._models_box.clear()
            with self._models_box:
                ui.label("Modele").classes("font-semibold text-green-400")
                for key, role in roles:
                    name = getattr(runtime.settings, key)
                    if not name:
                        continue
                    step = next((s for s in runtime.steps if s.key == key), None)
                    state = status_text.get(step.status, step.status) if step else "disabled"
                    full = name if ":" in name else f"{name}:latest"
                    loaded = snap.loaded.get(full) if snap else None
                    if loaded:
                        vram = loaded["size_vram"] / loaded["size"] if loaded["size"] else 0
                        state += f", in memory ({'GPU' if vram > 0.5 else 'CPU'})"
                    ui.label(f"{role}: {name} – {state}").classes("text-xs")
                ui.separator().classes("my-1")
                ui.label("Usage").classes("font-semibold text-green-400")
                if snap:
                    ram = percent(snap.ram)
                    if snap.ram_used_gb:
                        ram += f" ({snap.ram_used_gb:.1f} / {snap.ram_total_gb:.1f} GB)"
                    ui.label(f"RAM: {ram}").classes("text-xs")
                    ui.label(f"GPU: {percent(snap.gpu)}").classes("text-xs")
                    ui.label(f"CPU: {percent(snap.cpu)}").classes("text-xs")
                else:
                    ui.label("no data").classes("text-xs")

        refresh()
        ui.timer(2.0, refresh)

    async def preparing(self, runtime: LocalRuntime) -> None:
        if runtime.done and runtime.state in (State.READY, State.OFF) and not runtime.warnings and not runtime.fatal:
            return
        future = self._new_future()
        overlays.preparing_overlay(runtime, lambda: self._resolve(True))
        await future

    async def start_screen(self, title: str) -> str:
        """Returns 'start' (full version) or 'demo'."""
        future = self._new_future()
        overlay = overlays.start_overlay(title, self._resolve)
        mode = await future
        overlay.delete()
        return mode

    def set_demo(self, on: bool) -> None:
        """'Demo mode' badge in the header."""
        self._demo_chip.set_visibility(on)

    def reset(self) -> None:
        """Clears the conversation (without reloading the page) - before another conversation in the same window."""
        self.stream.clear()
        self.status(None)
        self._enable_input(False)
        self.client.run_javascript("window.scrollTo({top: 0})")

    async def restart_choice(self, demo: bool = False) -> str:
        """After clicking 'Start over'. Full version: 'preferences' or 'restart'.
        Demo: 'preferences', 'demo' (demo from scratch) or 'real' (switch to the full version)."""
        while True:
            future = self._new_future()
            with self.stream:
                button = ui.button("Start over", icon="refresh", on_click=lambda: self._resolve("open")) \
                    .props("outline no-caps color=green")
            self._scroll()
            await future
            button.delete()
            future = self._new_future()
            overlay = overlays.restart_overlay(self._resolve, demo=demo)
            choice = await future
            overlay.delete()
            if choice != "cancel":
                return choice

    def _new_future(self) -> asyncio.Future:
        self._future = self._loop.create_future()
        return self._future

    def _resolve(self, value: Any) -> None:
        if self._future is not None and not self._future.done():
            self._future.set_result(value)

    def _enable_input(self, enabled: bool, placeholder: str = "Write a reply…",
                      locked: str = "Just a moment…") -> None:
        """Message field: active only when something can be written; otherwise clearly locked."""
        self._input.props(f'placeholder="{placeholder if enabled else locked}"')
        self._input.set_enabled(enabled)
        self._send_button.set_enabled(enabled)
        self._input.classes(remove="input-locked" if enabled else "", add="" if enabled else "input-locked")
        self._lock_icon.set_visibility(not enabled)
        self._send_button.classes(add="grad" if enabled else "send-locked",
                                  remove="send-locked" if enabled else "grad")
        if enabled:
            self._input.run_method("focus")

    def _send(self) -> None:
        text = (self._input.value or "").strip()
        if text and self._future is not None and not self._future.done():
            self._input.value = ""
            self._resolve(Reply(text=text))

    async def ask(self, question: str, quick: list[str] | None = None,
                  placeholder: str = "Write a reply…", allow_text: bool = True,
                  tiles: list[tuple[str, str]] | None = None) -> Reply:
        """tiles: (title, goal text) - suggestion tiles; a click sends the text like a typed answer."""
        self.status(None)
        self.say(question)
        future = self._new_future()
        buttons = None
        if quick:
            with self.stream:
                with ui.row().classes("gap-2 pl-2") as buttons:
                    for option in quick:
                        ui.button(option, on_click=lambda o=option: self._resolve(Reply(text=o, quick=o))) \
                            .props("outline rounded no-caps color=green")
        elif tiles:
            with self.stream:
                with ui.row().classes("w-full max-w-[85%] gap-3 pl-2 no-wrap items-stretch") as buttons:
                    for title, text in tiles:
                        with ui.card().classes("goal-tile flex-1 cursor-pointer") \
                                .on("click", lambda t=text: self._resolve(Reply(text=t))):
                            with ui.row().classes("items-center gap-2 no-wrap"):
                                ui.icon("lightbulb").classes("text-xl text-yellow-400")
                                ui.label(title).classes("font-semibold grad-text")
                            ui.label(text).classes("text-sm muted")
        self._enable_input(allow_text, placeholder, locked="Choose one of the options above ↑")
        self._scroll()
        reply: Reply = await future
        self._enable_input(False)
        if buttons is not None:
            buttons.delete()
        self.user_says(reply.text)
        return reply

    async def confirm(self, question: str, yes: str = "Yes", no: str = "No") -> bool:
        reply = await self.ask(question, quick=[yes, no], allow_text=False)
        return reply.quick == yes

    async def choose(self, question: str, options: dict[str, str]) -> str:
        """options: code -> button label. Returns the code."""
        reply = await self.ask(question, quick=list(options.values()), allow_text=False)
        return next(code for code, label in options.items() if label == reply.quick)

    async def _card(self, build: Callable[[Callable[[Any], None]], None]) -> Any:
        self.status(None)
        self._enable_input(False, locked="Use the form above ↑")
        future = self._new_future()
        with self.stream:
            build(self._resolve)
        self._scroll()
        return await future

    async def choose_browser(self, options: list) -> tuple[str, str | None]:
        """Card with the list of browsers (exactly one selected). Returns (action, name)."""
        action, name = await self._card(lambda done: forms.browser_choice_card(options, done))
        self.user_says({"export": f"Get history from: {name}", "files": "Read history from files",
                        "skip": "Skip history"}[action])
        return action, name

    async def wait_or_cancel(self, text: str, work: Awaitable[Any], on_cancel: Callable[[], None],
                             cancel_label: str = "Cancel") -> tuple[Any, bool]:
        """Waits for `work` while showing a cancel button. Returns (result, was_cancelled)."""
        self.say(text)
        future = self._new_future()
        with self.stream:
            with ui.row().classes("gap-2 pl-2") as buttons:
                ui.button(cancel_label, on_click=lambda: self._resolve(True)) \
                    .props("outline rounded no-caps color=green")
        self._enable_input(False, locked="Waiting for the browser…")
        self._scroll()
        task = asyncio.ensure_future(work)
        await asyncio.wait({task, future}, return_when=asyncio.FIRST_COMPLETED)
        cancelled = future.done() and not task.done()
        if cancelled:
            on_cancel()
        elif not future.done():
            future.cancel()
        try:
            result = await task
        finally:
            buttons.delete()
        if cancelled:
            self.user_says(cancel_label)
        return result, cancelled

    async def checklist(self, candidates: list[Candidate]) -> list[Subscription]:
        self.say("These sites also work without a subscription, so I don't know whether you pay for them. "
                 "You will fill in amounts and plans in the summary.")
        chosen = await self._card(lambda done: forms.checklist_card(candidates, done))
        self.user_says(", ".join(s.name for s in chosen) if chosen else "I don't pay for any of them.")
        return chosen

    async def upload_files(self, save: Callable[[str, bytes], Path]) -> list[Path]:
        files = await self._card(lambda done: forms.upload_card(save, done))
        self.user_says(f"Files uploaded: {len(files)}" if files else "Skipping files.")
        return files

    async def demo_upload(self, file_name: str, pages: list[Path]) -> list[str]:
        """Demo version: an upload card with an attached sample file. Returns [file name]."""
        files = await self._card(lambda done: forms.demo_upload_card(file_name, pages, done))
        self.user_says(f"Files uploaded: {len(files)}")
        return files

    async def manual_dialog(self, prefill: list[Subscription] | None = None, note: str = "") -> list[Subscription]:
        """Separate window (dialog) for adding many subscriptions manually. prefill: prefilled rows (demo)."""
        self.status(None)
        with self.stream:
            dialog = forms.manual_dialog(prefill, note)
        added = await dialog
        dialog.delete()
        self.user_says("Added: " + ", ".join(s.name for s in added) if added else "I'm not adding any manually.")
        return added or []

    async def subscription_list(self, subscriptions: list[Subscription]) -> ListAction:
        """Summary with editing of all data + a chat field for text corrections."""
        self.status(None)
        future = self._new_future()
        with self.stream:
            editor = ListEditor(subscriptions, lambda items: self._resolve(ListAction("next", items)))
        self._enable_input(True, "Text correction, e.g. \"Netflix costs 33 PLN\"…")
        self._scroll()
        result = await future
        self._enable_input(False)
        if isinstance(result, Reply):
            editor.close()
            self.user_says(result.text)
            return ListAction("text", editor.items, result.text)
        return result

    async def sliders(self, questions, levels: list[str], title: str = "Set what I should pay attention to") \
            -> dict[str, float]:
        answers = await self._card(lambda done: forms.sliders_card(questions, levels, done, title))
        self.user_says("Done.")
        return answers

    def table(self, report: Report) -> None:
        with self.stream:
            cards.report_card(report)
        self._scroll()

    def variants(self, variants: list[Variant], note: str = "") -> None:
        self.status(None)
        with self.stream:
            with ui.row().classes("w-full gap-4 items-stretch no-wrap"):
                for i, variant in enumerate(variants):
                    with ui.element("div").classes("flex-1 min-w-0 flex"):
                        cards.variant_card(variant, i, len(variants))
            if note:
                ui.label(note).classes("text-xs muted")
        self._scroll()
