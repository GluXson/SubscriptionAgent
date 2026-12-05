"""Zapis kazdego wywolania toola do logs/traces/*.jsonl."""

from __future__ import annotations

from core.tracing import log_event
from tools.hooks.context import HookContext


def after(ctx: HookContext) -> None:
    log_event(
        "tool",
        tool=ctx.spec.name,
        cached=ctx.cached,
        duration_ms=ctx.duration_ms,
        input=ctx.safe_input,
        output=ctx.safe_output,
    )


def on_error(ctx: HookContext) -> None:
    log_event(
        "tool_error",
        tool=ctx.spec.name,
        duration_ms=ctx.duration_ms,
        error=f"{type(ctx.error).__name__}: {ctx.error}",
        input=ctx.safe_input,
    )
