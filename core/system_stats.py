"""Resource usage (RAM, CPU, GPU) and models loaded in Ollama - for the "Models" panel in the window.

Measured in a background thread every few seconds; the UI only reads the last result.
GPU: nvidia-smi (NVIDIA cards), on Windows WMI performance counters as a fallback (any card).
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import requests

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WMI_GPU = ("(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine | "
           "Where-Object Name -like '*engtype_3D' | Measure-Object -Property UtilizationPercentage -Sum).Sum")


@dataclass
class Snapshot:
    cpu: float | None = None
    ram: float | None = None
    ram_used_gb: float | None = None
    ram_total_gb: float | None = None
    gpu: float | None = None
    gpu_source: str = ""
    loaded: dict[str, dict] = field(default_factory=dict)


def _nvidia() -> float | None:
    if not shutil.which("nvidia-smi"):
        return None
    result = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                            capture_output=True, text=True, timeout=4, creationflags=NO_WINDOW)
    values = [float(v) for v in result.stdout.split() if v.replace(".", "", 1).isdigit()]
    return max(values) if values else None


def _windows_gpu() -> float | None:
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", WMI_GPU],
                            capture_output=True, text=True, timeout=8, creationflags=NO_WINDOW)
    text = result.stdout.strip().replace(",", ".")
    return min(float(text), 100.0) if text else None


class SystemMonitor:
    def __init__(self, base_url: Callable[[], str], interval: float = 3.0):
        self.base_url = base_url
        self.interval = interval
        self.snapshot = Snapshot()
        self._gpu_method: str | None = None
        self._started = False

    def start(self) -> None:
        if not self._started:
            self._started = True
            threading.Thread(target=self._loop, name="system-monitor", daemon=True).start()

    def _gpu(self) -> tuple[float | None, str]:
        methods = [("nvidia-smi", _nvidia)]
        if platform.system() == "Windows":
            methods.append(("Windows counters", _windows_gpu))
        if self._gpu_method:
            methods = [m for m in methods if m[0] == self._gpu_method]
        for name, method in methods:
            try:
                value = method()
            except (OSError, subprocess.SubprocessError, ValueError):
                value = None
            if value is not None:
                self._gpu_method = name
                return value, name
        return None, ""

    def _loop(self) -> None:
        try:
            import psutil
        except ImportError:
            psutil = None
        if psutil:
            psutil.cpu_percent(interval=None)
        tick = 0
        while True:
            snap = Snapshot()
            if psutil:
                snap.cpu = psutil.cpu_percent(interval=None)
                memory = psutil.virtual_memory()
                snap.ram, snap.ram_used_gb, snap.ram_total_gb = memory.percent, memory.used / 1e9, memory.total / 1e9
            if tick % 2 == 0 or self.snapshot.gpu is None:
                snap.gpu, snap.gpu_source = self._gpu()
            else:
                snap.gpu, snap.gpu_source = self.snapshot.gpu, self.snapshot.gpu_source
            url = self.base_url()
            if url:
                try:
                    models = requests.get(f"{url}/api/ps", timeout=2).json().get("models", [])
                    snap.loaded = {m["name"]: {"size": m.get("size", 0), "size_vram": m.get("size_vram", 0)}
                                   for m in models}
                except (requests.RequestException, ValueError, KeyError):
                    pass
            self.snapshot = snap
            tick += 1
            time.sleep(self.interval)
