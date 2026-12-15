"""Validation of the tool input and output against its Input/Output schemas."""

from __future__ import annotations

from tools.hooks.context import HookContext


def before(ctx: HookContext) -> None:
    model = ctx.spec.Input
    if ctx.input_obj is None:
        ctx.input = model.model_validate(ctx.kwargs)
    elif isinstance(ctx.input_obj, model):
        ctx.input = ctx.input_obj
    else:
        ctx.input = model.model_validate(ctx.input_obj)


def after(ctx: HookContext) -> None:
    model = ctx.spec.Output
    if not isinstance(ctx.output, model):
        ctx.output = model.model_validate(ctx.output)
