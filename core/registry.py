"""Tool registry: discovers modules in tools/scripts and calls them through hooks.

Contract of every tool (file tools/scripts/<name>.py or package <name>/):

    NAME = "solver"          # == file name
    LABEL = "Pick a set"     # text for the user (progress in the UI)
    CRITICAL = True          # failed test -> the program does not start
    CACHEABLE = False        # optional: result stored in cache/tools
    USES_LLM = False         # optional: cache key depends on the model
    VERSION = "1"            # optional: a change invalidates the cache
    class Input(BaseModel): ...
    class Output(BaseModel): ...
    def run(inp: Input) -> Output: ...
"""

from __future__ import annotations

import asyncio
import importlib
import pkgutil
import time
from dataclasses import dataclass
from types import ModuleType
from typing import Any, Callable

from pydantic import BaseModel

REQUIRED = ("NAME", "LABEL", "CRITICAL", "Input", "Output", "run")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    label: str
    critical: bool
    cacheable: bool
    uses_llm: bool
    version: str
    Input: type[BaseModel]
    Output: type[BaseModel]
    run: Callable[[Any], Any]
    module: ModuleType


class ToolError(RuntimeError):
    def __init__(self, name: str, message: str):
        super().__init__(f"{name}: {message}")
        self.tool = name


class ToolDisabled(ToolError):
    pass


class Registry:
    def __init__(self, package: str = "tools.scripts"):
        self.package = package
        self._specs: dict[str, ToolSpec] | None = None
        self.disabled: dict[str, str] = {}

    def discover(self) -> dict[str, ToolSpec]:
        package = importlib.import_module(self.package)
        specs: dict[str, ToolSpec] = {}
        for info in pkgutil.iter_modules(package.__path__):
            if info.name.startswith("_"):
                continue
            module = importlib.import_module(f"{self.package}.{info.name}")
            missing = [attr for attr in REQUIRED if not hasattr(module, attr)]
            if missing:
                raise ToolError(info.name, f"missing contract elements: {', '.join(missing)}")
            if module.NAME != info.name:
                raise ToolError(info.name, f"NAME={module.NAME!r} differs from the file name")
            specs[info.name] = ToolSpec(
                name=module.NAME,
                label=module.LABEL,
                critical=bool(module.CRITICAL),
                cacheable=bool(getattr(module, "CACHEABLE", False)),
                uses_llm=bool(getattr(module, "USES_LLM", False)),
                version=str(getattr(module, "VERSION", "1")),
                Input=module.Input,
                Output=module.Output,
                run=module.run,
                module=module,
            )
        self._specs = specs
        return specs

    def specs(self) -> dict[str, ToolSpec]:
        return self._specs if self._specs is not None else self.discover()

    def get(self, name: str) -> ToolSpec:
        try:
            return self.specs()[name]
        except KeyError:
            raise ToolError(name, "unknown tool") from None

    def enabled(self, name: str) -> bool:
        return name in self.specs() and name not in self.disabled

    def disable(self, name: str, reason: str) -> None:
        self.disabled[name] = reason

    def call(self, name: str, input: BaseModel | dict | None = None, /, **kwargs: Any) -> Any:
        from tools import hooks
        from tools.hooks.context import HookContext

        spec = self.get(name)
        if name in self.disabled:
            raise ToolDisabled(name, f"disabled: {self.disabled[name]}")

        ctx = HookContext(spec=spec, kwargs=kwargs, input_obj=input)
        try:
            for hook in hooks.BEFORE:
                hook(ctx)
            if not ctx.cached:
                ctx.output = spec.run(ctx.input)
            ctx.duration_ms = round((time.perf_counter() - ctx.started) * 1000, 2)
            for hook in hooks.AFTER:
                hook(ctx)
            return ctx.output
        except Exception as error:
            ctx.error = error
            ctx.duration_ms = round((time.perf_counter() - ctx.started) * 1000, 2)
            for hook in hooks.ON_ERROR:
                try:
                    hook(ctx)
                except Exception:
                    pass
            if isinstance(error, ToolError):
                raise
            raise ToolError(name, f"{type(error).__name__}: {error}") from error

    async def acall(self, name: str, input: BaseModel | dict | None = None, /, **kwargs: Any) -> Any:
        """UI version: runs the tool in a thread so the interface is not blocked."""
        return await asyncio.to_thread(self.call, name, input, **kwargs)


tools = Registry()
