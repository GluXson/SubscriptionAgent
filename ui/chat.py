"""API czatu dla main.py: kazda metoda pokazuje cos w oknie, a metody async czekaja na uzytkownika.

    await chat.preparing(runtime)            -> ekran przygotowania (Ollama + modele) z paskiem postepu
    await chat.start_screen(tytul)           -> ekran Start / Demo ('start' albo 'demo')
    await chat.choose("Pytanie?", {...})     -> kod wybranej odpowiedzi
    await chat.subscription_list(...)        -> zestawienie z edycja
    chat.table(raport), chat.variants(warianty)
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

BOT = "Asystent"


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
            self._demo_chip = ui.chip("Tryb demo – przykładowe dane", icon="science") \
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
        """Krotka informacja + rozwijane szczegoly (np. raport diagnostyczny) z przyciskiem 'Kopiuj'."""
        with self.stream:
            with ui.column().classes("w-full max-w-[85%] gap-1"):
                ui.label(summary).classes("notice notice-warning")
                with ui.expansion(title, icon="description").classes("w-full details-box").props("dense"):
                    ui.label(text).classes("details-text")
                    ui.button("Kopiuj", icon="content_copy",
                              on_click=lambda: (ui.clipboard.write(text), ui.notify("Skopiowano"))) \
                        .props("flat dense no-caps color=green")
        self._scroll()

    def changes_bar(self, summary: str, items: list[str], warnings: list[str] | None = None) -> None:
        """Jeden zolty pasek z podsumowaniem i rozwijana lista zmian (np. po wgraniu faktur)."""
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
        """Gdy model pracuje dluzej niz chwile: 'Model mysli… 12 s' (zeby bylo widac, ze cos sie dzieje)."""
        busy = ACTIVITY.current()
        if busy and busy[1] >= 1.0:
            label, seconds = busy
            self._thinking.text = f"{label} – model myśli… {seconds:.0f} s"
        else:
            self._thinking.text = ""
        self._status.set_visibility(bool(self._status_text))
        self._thinking.set_visibility(bool(self._thinking.text))
        self._status_row.set_visibility(bool(self._status_text or self._thinking.text))

    def on_progress(self, event: ProgressEvent) -> None:
        """Wywolywane z watku toola - przekazujemy do petli UI."""
        def apply() -> None:
            if event.state == "start":
                self.status(f"{event.label}…")
            elif event.state == "info" and event.detail:
                self.status(event.detail)
        self._loop.call_soon_threadsafe(apply)

    def attach_runtime(self, runtime: LocalRuntime, monitor=None) -> None:
        """Panel 'Modele': rola i stan kazdego modelu + zuzycie RAM, GPU i CPU (po najechaniu)."""
        roles = (("model", "Logika i rozmowa"), ("vision_model", "Odczyt zdjęć i faktur (OCR)"),
                 ("embed_model", "Wyszukiwanie w regulaminach"))
        status_text = {"done": "gotowy", "active": "pobieranie…", "pending": "oczekuje", "failed": "niedostępny",
                       "skipped": "pominięty"}

        def percent(value) -> str:
            return f"{value:.0f}%" if value is not None else "brak danych"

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
                    state = status_text.get(step.status, step.status) if step else "wyłączony"
                    full = name if ":" in name else f"{name}:latest"
                    loaded = snap.loaded.get(full) if snap else None
                    if loaded:
                        vram = loaded["size_vram"] / loaded["size"] if loaded["size"] else 0
                        state += f", w pamięci ({'GPU' if vram > 0.5 else 'CPU'})"
                    ui.label(f"{role}: {name} – {state}").classes("text-xs")
                ui.separator().classes("my-1")
                ui.label("Zużycie").classes("font-semibold text-green-400")
                if snap:
                    ram = percent(snap.ram)
                    if snap.ram_used_gb:
                        ram += f" ({snap.ram_used_gb:.1f} / {snap.ram_total_gb:.1f} GB)".replace(".", ",")
                    ui.label(f"RAM: {ram}").classes("text-xs")
                    ui.label(f"GPU: {percent(snap.gpu)}").classes("text-xs")
                    ui.label(f"CPU: {percent(snap.cpu)}").classes("text-xs")
                else:
                    ui.label("brak danych").classes("text-xs")

        refresh()
        ui.timer(2.0, refresh)

    async def preparing(self, runtime: LocalRuntime) -> None:
        if runtime.done and runtime.state in (State.READY, State.OFF) and not runtime.warnings and not runtime.fatal:
            return
        future = self._new_future()
        overlays.preparing_overlay(runtime, lambda: self._resolve(True))
        await future

    async def start_screen(self, title: str) -> str:
        """Zwraca 'start' (pelna wersja) albo 'demo'."""
        future = self._new_future()
        overlay = overlays.start_overlay(title, self._resolve)
        mode = await future
        overlay.delete()
        return mode

    def set_demo(self, on: bool) -> None:
        """Znacznik 'Tryb demo' w naglowku."""
        self._demo_chip.set_visibility(on)

    def reset(self) -> None:
        """Czysci rozmowe (bez przeladowania strony) - przed kolejna rozmowa w tym samym oknie."""
        self.stream.clear()
        self.status(None)
        self._enable_input(False)
        self.client.run_javascript("window.scrollTo({top: 0})")

    async def restart_choice(self, demo: bool = False) -> str:
        """Po kliknieciu 'Zacznij od nowa'. Pelna wersja: 'preferences' albo 'restart'.
        Demo: 'preferences', 'demo' (demo od zera) albo 'real' (przejscie do pelnej wersji)."""
        while True:
            future = self._new_future()
            with self.stream:
                button = ui.button("Zacznij od nowa", icon="refresh", on_click=lambda: self._resolve("open")) \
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

    def _enable_input(self, enabled: bool, placeholder: str = "Napisz odpowiedź…",
                      locked: str = "Chwileczkę…") -> None:
        """Pole wiadomosci: aktywne tylko, gdy mozna cos napisac; inaczej wyraznie zablokowane."""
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
                  placeholder: str = "Napisz odpowiedź…", allow_text: bool = True,
                  tiles: list[tuple[str, str]] | None = None) -> Reply:
        """tiles: (tytul, tekst celu) - kafelki-podpowiedzi; klikniecie wysyla tekst jak wpisana odpowiedz."""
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
        self._enable_input(allow_text, placeholder, locked="Wybierz jedną z opcji powyżej ↑")
        self._scroll()
        reply: Reply = await future
        self._enable_input(False)
        if buttons is not None:
            buttons.delete()
        self.user_says(reply.text)
        return reply

    async def confirm(self, question: str, yes: str = "Tak", no: str = "Nie") -> bool:
        reply = await self.ask(question, quick=[yes, no], allow_text=False)
        return reply.quick == yes

    async def choose(self, question: str, options: dict[str, str]) -> str:
        """options: kod -> etykieta przycisku. Zwraca kod."""
        reply = await self.ask(question, quick=list(options.values()), allow_text=False)
        return next(code for code, label in options.items() if label == reply.quick)

    async def _card(self, build: Callable[[Callable[[Any], None]], None]) -> Any:
        self.status(None)
        self._enable_input(False, locked="Użyj formularza powyżej ↑")
        future = self._new_future()
        with self.stream:
            build(self._resolve)
        self._scroll()
        return await future

    async def choose_browser(self, options: list) -> tuple[str, str | None]:
        """Karta z lista przegladarek (dokladnie jedna zaznaczona). Zwraca (akcja, nazwa)."""
        action, name = await self._card(lambda done: forms.browser_choice_card(options, done))
        self.user_says({"export": f"Pobierz historię z: {name}", "files": "Odczytaj historię z plików",
                        "skip": "Pomiń historię"}[action])
        return action, name

    async def wait_or_cancel(self, text: str, work: Awaitable[Any], on_cancel: Callable[[], None],
                             cancel_label: str = "Anuluj") -> tuple[Any, bool]:
        """Czeka na `work`, pokazujac przycisk anulowania. Zwraca (wynik, czy_anulowano)."""
        self.say(text)
        future = self._new_future()
        with self.stream:
            with ui.row().classes("gap-2 pl-2") as buttons:
                ui.button(cancel_label, on_click=lambda: self._resolve(True)) \
                    .props("outline rounded no-caps color=green")
        self._enable_input(False, locked="Czekam na przeglądarkę…")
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
        self.say("Te strony działają także bez subskrypcji, więc nie wiem, czy za nie płacisz. "
                 "Kwoty i plany uzupełnisz w zestawieniu.")
        chosen = await self._card(lambda done: forms.checklist_card(candidates, done))
        self.user_says(", ".join(s.name for s in chosen) if chosen else "Nie płacę za żadną z nich.")
        return chosen

    async def upload_files(self, save: Callable[[str, bytes], Path]) -> list[Path]:
        files = await self._card(lambda done: forms.upload_card(save, done))
        self.user_says(f"Wgrano plików: {len(files)}" if files else "Pomijam pliki.")
        return files

    async def demo_upload(self, file_name: str, pages: list[Path]) -> list[str]:
        """Wersja demo: karta wgrywania z dolaczonym przykladowym plikiem. Zwraca [nazwa pliku]."""
        files = await self._card(lambda done: forms.demo_upload_card(file_name, pages, done))
        self.user_says(f"Wgrano plików: {len(files)}")
        return files

    async def manual_dialog(self, prefill: list[Subscription] | None = None, note: str = "") -> list[Subscription]:
        """Osobne okno (dialog) do recznego dodania wielu subskrypcji. prefill: wiersze wpisane z gory (demo)."""
        self.status(None)
        with self.stream:
            dialog = forms.manual_dialog(prefill, note)
        added = await dialog
        dialog.delete()
        self.user_says("Dodano: " + ", ".join(s.name for s in added) if added else "Nie dodaję ręcznie.")
        return added or []

    async def subscription_list(self, subscriptions: list[Subscription]) -> ListAction:
        """Zestawienie z edycja wszystkich danych + pole czatu na poprawki tekstem."""
        self.status(None)
        future = self._new_future()
        with self.stream:
            editor = ListEditor(subscriptions, lambda items: self._resolve(ListAction("next", items)))
        self._enable_input(True, "Poprawka tekstem, np. „Netflix kosztuje 33 zł”…")
        self._scroll()
        result = await future
        self._enable_input(False)
        if isinstance(result, Reply):
            editor.close()
            self.user_says(result.text)
            return ListAction("text", editor.items, result.text)
        return result

    async def sliders(self, questions, levels: list[str]) -> dict[str, float]:
        answers = await self._card(lambda done: forms.sliders_card(questions, levels, done))
        self.user_says("Ustawione.")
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
