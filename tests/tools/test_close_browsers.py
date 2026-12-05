"""Testy close_browsers: komendy dla Windows i Linuksa, tryb na sucho, zamykanie po PID."""

from core.registry import tools
from tools.scripts.close_browsers import commands_for


def test_windows_commands_close_gently_whole_process_tree():
    commands = commands_for(["Google Chrome", "Microsoft Edge"], system="Windows")
    assert ["taskkill", "/T", "/IM", "chrome.exe"] in commands
    assert ["taskkill", "/T", "/IM", "msedge.exe"] in commands
    assert not any("/F" in c for c in commands)
    assert not any("firefox.exe" in c for c in commands)


def test_linux_commands():
    commands = commands_for(["Firefox"], system="Linux")
    assert ["pkill", "-TERM", "-x", "firefox"] in commands and all(c[0] == "pkill" for c in commands)


def test_dry_run_does_not_kill_anything():
    out = tools.call("close_browsers", browsers=["Google Chrome"], dry_run=True)
    assert out.commands and not out.closed


def test_closing_when_nothing_runs():
    out = tools.call("close_browsers", browsers=["Vivaldi"], wait_s=0)
    assert out.still_running == []


def test_closes_exact_processes_by_pid():
    import subprocess
    import sys

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        out = tools.call("close_browsers", pids=[child.pid], grace_s=1, wait_s=0)
        assert (out.closed or out.forced) and out.commands == [] and out.still_running == []
        assert child.wait(timeout=10) is not None
    finally:
        if child.poll() is None:
            child.kill()


def test_process_ignoring_close_request_is_forced_after_grace():
    import subprocess
    import sys

    stubborn = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('ok', flush=True); time.sleep(60)"
    child = subprocess.Popen([sys.executable, "-c", stubborn], stdout=subprocess.PIPE, text=True)
    try:
        child.stdout.readline()
        out = tools.call("close_browsers", pids=[child.pid], grace_s=0.5, wait_s=0)
        assert out.forced and out.still_running == []
        assert child.wait(timeout=10) is not None
    finally:
        if child.poll() is None:
            child.kill()
