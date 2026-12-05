"""Informacje o postepie dla UI.

UI ustawia sluchacza przez `set_listener`. Zmienna kontekstowa przechodzi do watku
toola (asyncio.to_thread kopiuje kontekst), wiec toole moga tez wywolac
`report("...")` w trakcie dlugiej pracy.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Callable, Literal

from tools.hooks.context import HookContext


@dataclass
class ProgressEvent:
    tool: str
    label: str
    state: Literal["start", "done", "error", "info"]
    detail: str = ""


Listener = Callable[[ProgressEvent], None]
_listener: ContextVar[Listener | None] = ContextVar("progress_listener", default=None)


def set_listener(listener: Listener | None) -> Token:
    return _listener.set(listener)


def emit(event: ProgressEvent) -> None:
    listener = _listener.get()
    if listener is not None:
        try:
            listener(event)
        except Exception:
            pass


def report(detail: str, tool: str = "") -> None:
    emit(ProgressEvent(tool=tool, label="", state="info", detail=detail))


def before(ctx: HookContext) -> None:
    emit(ProgressEvent(ctx.spec.name, ctx.spec.label, "start"))


def after(ctx: HookContext) -> None:
    emit(ProgressEvent(ctx.spec.name, ctx.spec.label, "done", "z cache" if ctx.cached else ""))


def on_error(ctx: HookContext) -> None:
    emit(ProgressEvent(ctx.spec.name, ctx.spec.label, "error", str(ctx.error)))
