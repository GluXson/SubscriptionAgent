"""Przygotowuje zanonimizowane kopie wejscia i wyjscia dla logow."""

from __future__ import annotations

from core.redact import redact
from tools.hooks.context import HookContext


def after(ctx: HookContext) -> None:
    ctx.safe_input = redact(ctx.input if ctx.input is not None else ctx.kwargs)
    ctx.safe_output = redact(ctx.output) if ctx.output is not None else None
