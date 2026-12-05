"""Sprawdza, ktore przegladarki sa uruchomione (otwarta przegladarka blokuje plik historii)."""

from __future__ import annotations

import platform
import subprocess

from pydantic import BaseModel, Field

NAME = "running_browsers"
LABEL = "Sprawdzanie otwartych przeglądarek"
CRITICAL = False

PROCESSES = {
    "chrome": "Google Chrome",
    "google-chrome": "Google Chrome",
    "chromium": "Chromium",
    "chromium-browser": "Chromium",
    "msedge": "Microsoft Edge",
    "microsoft-edge": "Microsoft Edge",
    "firefox": "Firefox",
    "firefox-bin": "Firefox",
    "brave": "Brave",
    "opera": "Opera",
    "opera_gx": "Opera GX",
    "vivaldi": "Vivaldi",
    "vivaldi-bin": "Vivaldi",
    "browser": "Yandex",
    "arc": "Arc",
    "zen": "Zen",
    "librewolf": "LibreWolf",
    "waterfox": "Waterfox",
    "floorp": "Floorp",
    "thorium": "Thorium",
}


class Input(BaseModel):
    process_names: list[str] | None = None


class Output(BaseModel):
    running: list[str] = Field(default_factory=list)
    checked: bool = True
    note: str = ""


def list_processes() -> list[str]:
    try:
        import psutil

        return [p.info["name"] or "" for p in psutil.process_iter(["name"])]
    except Exception:
        pass
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if platform.system() == "Windows":
        result = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                                timeout=15, creationflags=flags, errors="replace")
        return [line.split('","')[0].strip('"') for line in result.stdout.splitlines() if line.strip()]
    result = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True, timeout=15, errors="replace")
    return [line.strip().rsplit("/", 1)[-1] for line in result.stdout.splitlines() if line.strip()]


def run(inp: Input) -> Output:
    try:
        names = inp.process_names if inp.process_names is not None else list_processes()
    except (OSError, subprocess.SubprocessError) as error:
        return Output(checked=False, note=f"Nie udało się sprawdzić procesów: {error}")
    running = set()
    for raw in names:
        name = raw.lower().removesuffix(".exe")
        if name in PROCESSES:
            running.add(PROCESSES[name])
    return Output(running=sorted(running))
