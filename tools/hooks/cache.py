"""Cache of results of tools with CACHEABLE = True (cache/tools/<tool>/<hash>.json)."""

from __future__ import annotations

import hashlib

from core.paths import paths
from llm.client import fingerprint
from tools.hooks.context import HookContext


def _file(ctx: HookContext):
    spec = ctx.spec
    parts = [spec.name, spec.version, ctx.input.model_dump_json()]
    if spec.uses_llm:
        parts.append(fingerprint())
    key = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]
    return paths.cache_dir(f"tools/{spec.name}") / f"{key}.json"


def before(ctx: HookContext) -> None:
    if not ctx.spec.cacheable:
        return
    file = _file(ctx)
    if file.is_file():
        try:
            ctx.output = ctx.spec.Output.model_validate_json(file.read_text(encoding="utf-8"))
            ctx.cached = True
        except ValueError:
            file.unlink(missing_ok=True)


def after(ctx: HookContext) -> None:
    if ctx.spec.cacheable and not ctx.cached and ctx.output is not None:
        _file(ctx).write_text(ctx.output.model_dump_json(), encoding="utf-8")
