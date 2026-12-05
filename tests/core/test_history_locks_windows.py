"""Test integracyjny (tylko Windows): prawdziwy proces trzyma blokade zakresu pliku (LockFile przez msvcrt.locking).

Uruchamianie recznie: python -m pytest tests/core/test_history_locks_windows.py
Nie jest czescia selfchecku - zalezy od zachowania systemu i Restart Managera.
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="blokady zakresu pliku tylko na Windows")

HOLDER = textwrap.dedent("""
    import msvcrt, sys, time
    path, offset, length = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    file = open(path, "r+b")
    file.seek(offset)
    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, length)
    print("ready", flush=True)
    time.sleep(60)
""")


def hold_lock(path, offset: int, length: int) -> subprocess.Popen:
    child = subprocess.Popen([sys.executable, "-c", HOLDER, str(path), str(offset), str(length)],
                             stdout=subprocess.PIPE, text=True)
    assert child.stdout.readline().strip() == "ready"
    return child


def make_history(path):
    epoch = datetime(1601, 1, 1, tzinfo=timezone.utc)
    moment = datetime.now(timezone.utc) - timedelta(days=1)
    conn = sqlite3.connect(path)
    conn.executescript("PRAGMA page_size = 4096;"
                       "CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT);"
                       "CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER);")
    for i in range(1, 400):
        conn.execute("INSERT INTO urls VALUES (?, ?)", (i, f"https://www.netflix.com/title/{i}?" + "x" * 200))
        conn.execute("INSERT INTO visits (url, visit_time) VALUES (?, ?)",
                     (i, int((moment - epoch).total_seconds() * 1_000_000)))
    conn.commit()
    conn.close()
    return path


def test_locked_sqlite_lock_page_is_zero_filled_and_rest_identical(tmp_path, monkeypatch):
    import tools.scripts.browser_history as bh

    data = bytes(range(256)) * 64
    source = tmp_path / "plik.bin"
    source.write_bytes(data)
    monkeypatch.setattr(bh, "CHUNK", 4096)
    monkeypatch.setattr(bh, "LOCK_REGION", range(8192, 8192 + 512))
    child = hold_lock(source, 8192 + 10, 20)
    try:
        bh.shared_copy(source, tmp_path / "kopia.bin")
    finally:
        child.kill()
        child.wait()
    copied = (tmp_path / "kopia.bin").read_bytes()
    assert len(copied) == len(data)
    assert copied[8192:8192 + bh.BLOCK] == b"\0" * bh.BLOCK
    assert copied[:8192] == data[:8192] and copied[8192 + bh.BLOCK:] == data[8192 + bh.BLOCK:]


def test_lock_on_data_is_reported_as_locked_with_owner(tmp_path):
    from core.paths import paths
    from core.registry import tools

    history = make_history(tmp_path / "History")
    child = hold_lock(history, 8192, 4096)
    try:
        with paths.sandbox(tmp_path / "sandbox"):
            out = tools.call("browser_history", sources=[
                {"browser": "Chrome", "kind": "chromium", "path": str(history)}])
    finally:
        child.kill()
        child.wait()
    source = out.sources[0]
    assert source.error and source.locked
    assert child.pid in source.locked_pids
    with paths.sandbox(tmp_path / "sandbox"):
        assert not list(paths.cache_dir("history").iterdir())
