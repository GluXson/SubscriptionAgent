"""Zamyka przegladarki RAZEM z procesami w tle (za zgoda uzytkownika).

Chrome ("Kontynuuj dzialanie aplikacji w tle") i Edge ("Przyspieszenie uruchamiania") dzialaja
dalej po zamknieciu okien i potrafia trzymac blokade pliku historii.

Kolejnosc: najpierw lagodnie (taskkill bez /F, SIGTERM) - przegladarka zapisuje sesje i sama konczy
procesy. Po grace_s sekundach wymuszane jest zamkniecie TYLKO procesow wskazanych przez PID
(z Restart Managera - dokladnie tych, ktore trzymaja plik). Przegladarki wskazane nazwa nigdy nie sa
zabijane - jesli nadal dzialaja, trafiaja do still_running.
"""

from __future__ import annotations

import platform
import subprocess
import time

from pydantic import BaseModel, Field

from tools.scripts.running_browsers import PROCESSES, list_processes

NAME = "close_browsers"
LABEL = "Zamykanie przeglądarek"
CRITICAL = False


class Input(BaseModel):
    browsers: list[str] | None = None
    pids: list[int] = Field(default_factory=list)
    dry_run: bool = False
    grace_s: float = 6.0
    wait_s: float = 1.0


class Output(BaseModel):
    commands: list[list[str]] = Field(default_factory=list)
    closed: list[str] = Field(default_factory=list)
    forced: list[str] = Field(default_factory=list)
    still_running: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def commands_for(browsers: list[str] | None, system: str | None = None) -> list[list[str]]:
    """Lagodne zamkniecie po nazwie procesu (bez /F i bez SIGKILL)."""
    system = system or platform.system()
    names = sorted({proc for proc, label in PROCESSES.items() if browsers is None or label in browsers})
    if system == "Windows":
        return [["taskkill", "/T", "/IM", f"{name}.exe"] for name in names]
    return [["pkill", "-TERM", "-x", name] for name in names]


def _run(command: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, text=True, timeout=20,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), errors="replace")


def _family(pid: int) -> list:
    import psutil

    parent = psutil.Process(pid)
    return parent.children(recursive=True) + [parent]


def ask_pids_to_close(pids: list[int], system: str | None = None) -> dict[int, str]:
    """Prosi procesy (z potomnymi) o zamkniecie. Zwraca pid -> nazwa dla tych, ktore istnialy."""
    import psutil

    system = system or platform.system()
    names: dict[int, str] = {}
    for pid in pids:
        try:
            names[pid] = psutil.Process(pid).name()
        except psutil.Error:
            continue
        if system == "Windows":
            try:
                _run(["taskkill", "/T", "/PID", str(pid)])
            except (OSError, subprocess.SubprocessError):
                pass
            continue
        try:
            for proc in _family(pid):
                try:
                    proc.terminate()
                except psutil.Error:
                    pass
        except psutil.Error:
            pass
    return names


def force_pids(pids: list[int]) -> list[str]:
    """Wymusza zamkniecie procesow (z potomnymi), ktore nie zamknely sie same."""
    import psutil

    forced = []
    for pid in pids:
        try:
            family = _family(pid)
            name = family[-1].name()
        except psutil.Error:
            continue
        for proc in family:
            try:
                proc.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(family, timeout=5)
        forced.append(name)
    return forced


def _running_labels() -> set[str]:
    return {PROCESSES[p.lower().removesuffix(".exe")] for p in list_processes()
            if p.lower().removesuffix(".exe") in PROCESSES}


def _alive(pid: int) -> str:
    try:
        import psutil

        proc = psutil.Process(pid)
        return proc.name() if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE else ""
    except Exception:
        return ""


def run(inp: Input) -> Output:
    by_name = inp.browsers is not None or not inp.pids
    out = Output(commands=commands_for(inp.browsers) if by_name else [])
    if inp.dry_run:
        return out

    for command in out.commands:
        try:
            if _run(command).returncode == 0:
                out.closed.append(command[-1].removesuffix(".exe"))
        except (OSError, subprocess.SubprocessError) as error:
            out.errors.append(f"{' '.join(command)}: {error}")
    asked: dict[int, str] = {}
    if inp.pids:
        try:
            asked = ask_pids_to_close(inp.pids)
        except Exception as error:
            out.errors.append(f"Nie udało się poprosić procesów o zamknięcie: {error}")

    targets = set(inp.browsers) if inp.browsers else None
    deadline = time.monotonic() + inp.grace_s
    while time.monotonic() < deadline:
        pids_left = [pid for pid in asked if _alive(pid)]
        try:
            names_left = (_running_labels() & targets if targets else _running_labels()) if by_name else set()
        except (OSError, subprocess.SubprocessError):
            names_left = set()
        if not pids_left and not names_left:
            break
        time.sleep(0.5)

    left = [pid for pid in asked if _alive(pid)]
    out.closed += sorted({name for pid, name in asked.items() if pid not in left})
    if left:
        try:
            out.forced = force_pids(left)
        except Exception as error:
            out.errors.append(f"Nie udało się zamknąć procesów: {error}")
    if out.forced or asked:
        time.sleep(inp.wait_s)

    if inp.pids and inp.browsers is None:
        out.still_running = sorted({name for pid in inp.pids if (name := _alive(pid))})
        return out
    try:
        running = _running_labels()
        out.still_running = sorted(running & set(inp.browsers)) if inp.browsers else sorted(running)
    except (OSError, subprocess.SubprocessError) as error:
        out.errors.append(f"Nie udało się sprawdzić procesów: {error}")
    return out
