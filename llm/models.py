"""Matching the model to the hardware when the settings have model = "auto" (default).

Qwen 3.5 (2B / 4B / 9B) is multimodal - the same model reads text and images, so one model
is downloaded instead of two. The size depends on the graphics card memory and, without one, on RAM:
- 9B: a card with at least 8 GB (on the CPU alone it would be too slow),
- 4B: a card with at least 4 GB or at least 12 GB of RAM,
- 2B: the rest.
Roles: agent_model = "auto" -> the tier above; model (the fast pipeline model) = "auto" -> one tier smaller than the
agent model (9B agent -> 4B pipeline, 4B -> 2B, 2B -> 2B). vision_model = "auto" -> the agent model (reading amounts
from scans needs the larger model).
"""

from __future__ import annotations

import platform
import re
import subprocess
from dataclasses import dataclass

from core.settings import LLMSettings

MULTIMODAL = re.compile(r"^(qwen3\.5|qwen3\.6|qwen3\.8|qwen3-vl|gemma4|gemma3(?!:1b)|mistral-small3|llama4)")
TIERS = [("qwen3.5:9b", 8.0, None), ("qwen3.5:4b", 4.0, 12.0), ("qwen3.5:2b", 0.0, 0.0)]
FALLBACK_VISION = "qwen3.5:4b"


@dataclass(frozen=True)
class Hardware:
    ram_gb: float
    vram_gb: float


def _nvidia_vram() -> float:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=8,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return max((float(line) / 1024 for line in out.split() if line.strip()), default=0.0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0


def _windows_vram() -> float:
    """Card memory from the registry (qwMemorySize) - also works for AMD and Intel Arc; WMI caps it at 4 GB."""
    script = ("Get-ItemProperty 'HKLM:\\SYSTEM\\ControlSet001\\Control\\Class\\"
              "{4d36e968-e325-11ce-bfc1-08002be10318}\\0*' -ErrorAction SilentlyContinue | "
              "ForEach-Object { $_.'HardwareInformation.qwMemorySize' }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                             timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return max((int(v) / 1024 ** 3 for v in out.split() if v.strip().isdigit()), default=0.0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0


def detect() -> Hardware:
    try:
        import psutil

        ram = psutil.virtual_memory().total / 1024 ** 3
    except Exception:
        ram = 8.0
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        return Hardware(ram_gb=ram, vram_gb=ram * 0.6)
    vram = _nvidia_vram()
    if not vram and platform.system() == "Windows":
        vram = _windows_vram()
    return Hardware(ram_gb=ram, vram_gb=vram)


def pick(hardware: Hardware) -> str:
    for name, min_vram, min_ram in TIERS:
        if hardware.vram_gb >= min_vram and min_vram > 0:
            return name
        if min_ram is not None and min_ram > 0 and hardware.ram_gb >= min_ram:
            return name
    return TIERS[-1][0]


def is_multimodal(model: str) -> bool:
    return bool(MULTIMODAL.match(model.lower()))


def smaller(model: str) -> str:
    """One tier down (the pipeline model is the fast one)."""
    names = [name for name, _, _ in TIERS]
    if model in names:
        return names[min(names.index(model) + 1, len(names) - 1)]
    return model


def resolve(settings: LLMSettings, hardware: Hardware | None = None) -> LLMSettings:
    """Settings with concrete model names (instead of "auto")."""
    hw = None
    agent = settings.agent_model
    if agent == "auto":
        agent = settings.model if settings.model != "auto" else pick(hw := hardware or detect())
    model = settings.model
    if model == "auto":
        model = smaller(agent)
    vision = settings.vision_model
    if vision == "auto":
        vision = agent if is_multimodal(agent) else (model if is_multimodal(model) else FALLBACK_VISION)
    return settings.model_copy(update={"model": model, "agent_model": agent, "vision_model": vision})
