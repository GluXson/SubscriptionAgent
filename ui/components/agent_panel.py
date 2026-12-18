"""One expandable panel for the whole agent run: the header shows what the agent is doing now, the list inside
shows every step (what it did, why, and what came back)."""

from __future__ import annotations

from nicegui import ui

COLORS = {"info": "text-green-400", "ok": "text-green-400", "warn": "text-yellow-300", "error": "text-red-400",
          "run": "text-yellow-300"}


class Entry:
    def __init__(self, icon_el, detail_el):
        self._icon = icon_el
        self._detail = detail_el

    def done(self, text: str, kind: str = "ok", icon: str | None = None) -> None:
        if text:
            self._detail.set_text(text)
            self._detail.set_visibility(True)
        self._icon.classes(remove=" ".join(COLORS.values()), add=COLORS.get(kind, COLORS["ok"]))
        if icon:
            self._icon.name = icon
            self._icon.update()


class AgentPanel:
    def __init__(self, title: str):
        self.expansion = ui.expansion(title, icon="smart_toy").classes("w-full max-w-[85%] details-box") \
            .props("dense expand-icon-class=text-green-400")
        with self.expansion:
            self.body = ui.column().classes("w-full gap-1 py-1")

    def title(self, text: str) -> None:
        self.expansion.set_text(text)

    def add(self, icon: str, title: str, detail: str = "", kind: str = "info") -> Entry:
        with self.body:
            with ui.row().classes("w-full items-start gap-2 no-wrap"):
                icon_el = ui.icon(icon).classes(f"{COLORS.get(kind, COLORS['info'])} text-base mt-0.5")
                with ui.column().classes("gap-0 min-w-0"):
                    ui.label(title).classes("text-sm font-medium wrap-text")
                    detail_el = ui.label(detail).classes("text-xs muted wrap-text")
                    detail_el.set_visibility(bool(detail))
        return Entry(icon_el, detail_el)
