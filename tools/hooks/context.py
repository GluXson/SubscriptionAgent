"""Kontekst wywolania toola przekazywany kolejnym hookom."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

if TYPE_CHECKING:
    from core.registry import ToolSpec


@dataclass
class HookContext:
    """Stan jednego wywolania toola, wspoldzielony przez wszystkie hooki."""

    spec: ToolSpec
    kwargs: dict[str, Any]
    input_obj: BaseModel | dict | None = None
    input: BaseModel | None = None
    output: BaseModel | None = None
    error: BaseException | None = None
    cached: bool = False
    started: float = field(default_factory=time.perf_counter)
    duration_ms: float = 0.0
    safe_input: Any = None
    safe_output: Any = None
