"""Testy browser_history: Chromium i Firefox, uszkodzone wiersze, zablokowane pliki, glebokie wyszukiwanie."""

from _helpers import NOW, days_ago, make_chromium_history, make_firefox_history

import pytest

from core.paths import paths
from core.registry import tools


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch):
    import tools.scripts.browser_history as bh

    monkeypatch.setattr(bh, "RETRY_DELAY_S", 0)


def test_reads_chromium_and_firefox(sandbox):
    chrome = make_chromium_history(sandbox / "chrome" / "History", [
        ("https://www.netflix.com/browse?token=SECRET", days_ago(2)),
        ("https://www.netflix.com/YourAccount", days_ago(40)),
        ("chrome://settings", days_ago(1)),
        ("https://stara.strona.pl/", days_ago(500)),
    ])
    firefox = make_firefox_history(sandbox / "ff" / "places.sqlite", [
        ("https://open.spotify.com/album/1", days_ago(5)),
    ])

    out = tools.call("browser_history", sources=[
        {"browser": "chrome:Default", "kind": "chromium", "path": str(chrome)},
        {"browser": "firefox:test", "kind": "firefox", "path": str(firefox)},
    ], since_days=365, now=NOW)

    hosts = sorted(v.host for v in out.visits)
    assert hosts == ["open.spotify.com", "www.netflix.com", "www.netflix.com"]
    assert out.read == ["chrome:Default", "firefox:test"]
    assert not out.errors
    assert all("token" not in v.path for v in out.visits)
    netflix = sorted((v for v in out.visits if "netflix" in v.host), key=lambda v: v.ts)
    assert abs((netflix[-1].ts - days_ago(2)).total_seconds()) < 1
    assert not list((paths.cache / "history").glob("*/*"))


def test_missing_database_is_reported_not_raised(sandbox):
    out = tools.call("browser_history", sources=[
        {"browser": "chrome:Brak", "kind": "chromium", "path": str(sandbox / "nie_ma" / "History")},
    ], now=NOW)
    assert out.visits == []
    assert out.errors and "chrome:Brak" in out.errors[0]


def test_no_sources_found(sandbox):
    out = tools.call("browser_history", sources=[], now=NOW)
    assert out.errors


def test_malformed_rows_are_skipped_not_fatal(sandbox):
    import sqlite3

    chrome = make_chromium_history(sandbox / "chrome2" / "History", [
        ("https://www.netflix.com/browse", days_ago(1)),
        ("http://[nieprawidlowy-ipv6/strona", days_ago(1)),
        ("https://www.max.com/", days_ago(3)),
    ])
    conn = sqlite3.connect(chrome)
    conn.execute("INSERT INTO urls VALUES (99, 'https://www.disneyplus.com/')")
    conn.execute("INSERT INTO visits (url, visit_time) VALUES (99, 9223372036854775000)")
    conn.commit()
    conn.close()

    out = tools.call("browser_history", sources=[
        {"browser": "chrome:Default", "kind": "chromium", "path": str(chrome)},
    ], now=NOW)
    assert sorted(v.host for v in out.visits) == ["www.max.com", "www.netflix.com"]
    assert out.sources[0].skipped == 2 and out.sources[0].method == "kopia współdzielona"
    assert not out.errors


def test_one_broken_browser_does_not_stop_others(sandbox):
    good = make_chromium_history(sandbox / "ok" / "History", [("https://www.netflix.com/", days_ago(1))])
    broken = sandbox / "zly" / "History"
    broken.parent.mkdir()
    broken.write_bytes(b"to nie jest baza sqlite")
    out = tools.call("browser_history", sources=[
        {"browser": "zepsuta", "kind": "chromium", "path": str(broken)},
        {"browser": "dobra", "kind": "chromium", "path": str(good)},
    ], now=NOW)
    assert out.read == ["dobra"] and len(out.visits) == 1
    assert out.sources[0].error and out.errors


def _winerror(code: int, text: str = "locked") -> OSError:
    error = OSError(13, text)
    error.winerror = code
    return error


def test_lock_errors_are_recognised_narrowly():
    import sqlite3

    from tools.scripts.browser_history import is_lock_error

    assert is_lock_error(_winerror(32, "being used by another process"))
    assert is_lock_error(_winerror(33, "another process has locked a portion of the file"))
    assert is_lock_error(sqlite3.OperationalError("database is locked"))
    assert not is_lock_error(PermissionError(13, "Access is denied"))
    assert not is_lock_error(_winerror(5, "Access is denied"))
    assert not is_lock_error(sqlite3.OperationalError("unable to open database file"))
    assert not is_lock_error(sqlite3.OperationalError("disk I/O error"))
    assert not is_lock_error(sqlite3.DatabaseError("database disk image is malformed"))


def test_permission_error_is_a_read_error_not_a_lock(sandbox, monkeypatch):
    import tools.scripts.browser_history as bh

    chrome = make_chromium_history(sandbox / "p" / "History", [("https://www.netflix.com/", days_ago(1))])

    def denied(*args, **kwargs):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(bh, "shared_copy", denied)
    monkeypatch.setattr(bh, "locking_processes", lambda path: (_ for _ in ()).throw(AssertionError("RM")))
    monkeypatch.setattr(bh.sqlite3, "connect", _refusing_connect(bh.sqlite3.connect))
    out = tools.call("browser_history", sources=[{"browser": "Chrome", "kind": "chromium", "path": str(chrome)}],
                     now=NOW)
    source = out.sources[0]
    assert source.error and not source.locked and not source.locked_by
    assert len([a for a in source.attempts if a.startswith("kopia współdzielona")]) == 3
    assert "zablokowany" not in out.errors[0]
    assert bh.outcome(out).state == "failed" and not bh.outcome(out).locked


def _refusing_connect(real):
    import sqlite3

    def connect(target, *args, **kwargs):
        if str(target).startswith("file:"):
            raise sqlite3.OperationalError("unable to open database file")
        return real(target, *args, **kwargs)

    return connect


def test_copy_does_not_depend_on_shutil_copy2(sandbox, monkeypatch):
    """Python 3.12 na Windows: copy2 -> CopyFile2 -> WinError 32, gdy Chrome trzyma plik. Nie uzywamy copy2."""
    import shutil

    def broken_copy2(*args, **kwargs):
        raise PermissionError(32, "The process cannot access the file because it is being used by another process")

    monkeypatch.setattr(shutil, "copy2", broken_copy2)
    chrome = make_chromium_history(sandbox / "c" / "History", [("https://www.netflix.com/", days_ago(1))])
    out = tools.call("browser_history", sources=[{"browser": "Chrome", "kind": "chromium", "path": str(chrome)}],
                     now=NOW)
    assert len(out.visits) == 1 and out.sources[0].method == "kopia współdzielona"


def test_deep_scan_finds_profiles_in_unusual_places(sandbox):
    from tools.scripts.browser_history import browser_name, deep_scan

    local = sandbox / "AppData" / "Local"
    yandex = make_chromium_history(local / "Yandex" / "YandexBrowser" / "User Data" / "Default" / "History",
                                   [("https://www.max.com/", days_ago(2))])
    (yandex.parent / "Preferences").write_text("{}")
    arc = make_chromium_history(local / "Packages" / "TheBrowserCompany.Arc_abc" / "LocalCache" / "Local" / "Arc"
                                / "User Data" / "Profile 1" / "History", [("https://www.netflix.com/", days_ago(1))])
    (arc.parent / "Preferences").write_text("{}")
    zen = make_firefox_history(sandbox / "AppData" / "Roaming" / "zen" / "Profiles" / "x.default" / "places.sqlite",
                               [("https://open.spotify.com/", days_ago(1))])
    no_profile = make_chromium_history(local / "SomeApp" / "History", [("https://a.pl/", days_ago(1))])
    (local / "Fake" / "User Data" / "Default").mkdir(parents=True)
    (local / "Fake" / "User Data" / "Default" / "History").write_text("to nie jest sqlite")
    (local / "Fake" / "User Data" / "Default" / "Preferences").write_text("{}")

    found = deep_scan([sandbox / "AppData"])
    paths_found = {s.path for s in found}
    assert str(yandex) in paths_found and str(arc) in paths_found and str(zen) in paths_found
    assert str(no_profile) not in paths_found and len(found) == 3
    names = {s.browser for s in found}
    assert {"Yandex (Default)", "Arc (Profile 1)", "Zen (x.default)"} == names
    assert browser_name(arc) == "Arc"

    out = tools.call("browser_history", sources=found, now=NOW)
    assert sorted(v.host for v in out.visits) == ["open.spotify.com", "www.max.com", "www.netflix.com"]


class _LockedFile:
    """Plik, w ktorym kilka bajtow jest zablokowanych jak przez LockFileEx w dzialajacej przegladarce."""

    def __init__(self, data: bytes, locked: range):
        import io

        self._io, self._locked = io.BytesIO(data), locked

    def read(self, size=-1):
        start = self._io.tell()
        end = len(self._io.getbuffer()) if size < 0 else start + size
        if start < self._locked.stop and end > self._locked.start:
            error = OSError(13, "The process cannot access the file because another process has locked a portion")
            error.winerror = 33
            raise error
        return self._io.read(size)

    def seek(self, pos):
        self._io.seek(pos)

    def fileno(self):
        return -1

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_locked_byte_region_is_zero_filled_not_fatal(sandbox, monkeypatch):
    import os

    import tools.scripts.browser_history as bh

    data = bytes(range(256)) * 4
    monkeypatch.setattr(bh, "CHUNK", 128)
    monkeypatch.setattr(bh, "BLOCK", 16)
    monkeypatch.setattr(bh, "LOCK_REGION", range(300, 305))
    monkeypatch.setattr(bh, "open_shared", lambda path: _LockedFile(data, range(300, 305)))
    monkeypatch.setattr(os, "fstat", lambda fd: type("S", (), {"st_size": len(data)})())
    target = sandbox / "copy.bin"
    bh.shared_copy(sandbox / "zrodlo", target)
    copied = target.read_bytes()
    assert len(copied) == len(data)
    assert copied[288:304] == b"\0" * 16 and copied[304:320] == b"\0" * 16
    assert copied[:288] == data[:288] and copied[320:] == data[320:]


def test_lock_outside_sqlite_lock_region_is_an_error(sandbox, monkeypatch):
    import os

    import tools.scripts.browser_history as bh

    data = bytes(range(256)) * 4
    monkeypatch.setattr(bh, "CHUNK", 128)
    monkeypatch.setattr(bh, "BLOCK", 16)
    monkeypatch.setattr(bh, "open_shared", lambda path: _LockedFile(data, range(600, 605)))
    monkeypatch.setattr(os, "fstat", lambda fd: type("S", (), {"st_size": len(data)})())
    with pytest.raises(OSError):
        bh.shared_copy(sandbox / "zrodlo", sandbox / "copy.bin")


def test_locked_file_names_the_process_holding_it(sandbox, monkeypatch):
    import tools.scripts.browser_history as bh

    chrome = make_chromium_history(sandbox / "c" / "History", [("https://www.netflix.com/", days_ago(1))])

    def locked(*args, **kwargs):
        raise _winerror(32, "The process cannot access the file because it is being used by another process")

    monkeypatch.setattr(bh, "_fetch", locked)
    monkeypatch.setattr(bh, "locking_processes", lambda path: [(4321, "chrome.exe"), (4400, "chrome.exe")])
    out = tools.call("browser_history", sources=[{"browser": "Chrome", "kind": "chromium", "path": str(chrome)}],
                     now=NOW)
    source = out.sources[0]
    assert source.locked and source.locked_by == ["chrome.exe"] and source.locked_pids == [4321, 4400]
    assert "chrome.exe" in out.errors[0]
    assert bh.outcome(out).locked == [source]
    text = bh.report_text(out, running=["Google Chrome"])
    assert "PID 4321" in text and "Uruchomione przeglądarki: Google Chrome" in text
    assert (paths.logs / "history_report.txt").is_file()


def test_zero_visits_in_window_is_not_a_failure(sandbox):
    from tools.scripts.browser_history import outcome

    chrome = make_chromium_history(sandbox / "old" / "History", [("https://www.netflix.com/", days_ago(400))])
    out = tools.call("browser_history", sources=[{"browser": "Chrome", "kind": "chromium", "path": str(chrome)}],
                     since_days=30, now=NOW)
    assert out.visits == [] and not out.errors and out.since_days == 30
    assert outcome(out).state == "no_visits"
    assert outcome(tools.call("browser_history", sources=[], now=NOW)).state == "none"


def test_foreign_scan_source_does_not_block_others(sandbox):
    from tools.scripts.browser_history import outcome

    good = make_chromium_history(sandbox / "ok" / "History", [("https://www.netflix.com/", days_ago(1))])
    broken = sandbox / "SomeApp" / "History"
    broken.parent.mkdir()
    broken.write_bytes(b"to nie jest baza sqlite")
    out = tools.call("browser_history", sources=[
        {"browser": "SomeApp (x)", "kind": "chromium", "path": str(broken), "foreign": True},
        {"browser": "Chrome", "kind": "chromium", "path": str(good)},
    ], now=NOW)
    result = outcome(out)
    assert result.state == "ok" and result.failed == [] and len(out.visits) == 1
    out_known = tools.call("browser_history", sources=[
        {"browser": "Edge", "kind": "chromium", "path": str(broken)},
        {"browser": "Chrome", "kind": "chromium", "path": str(good)},
    ], now=NOW)
    assert outcome(out_known).state == "partial"


def test_failed_attempts_leave_no_copies_and_close_connections(sandbox, monkeypatch):
    import sqlite3

    import tools.scripts.browser_history as bh

    opened = []
    real = sqlite3.connect

    def tracking(*args, **kwargs):
        connection = real(*args, **kwargs)
        opened.append(connection)
        return connection

    monkeypatch.setattr(bh.sqlite3, "connect", tracking)
    broken = sandbox / "zly" / "History"
    broken.parent.mkdir()
    broken.write_bytes(b"SQLite format 3\x00" + b"\xff" * 4096)
    out = tools.call("browser_history", sources=[{"browser": "Chrome", "kind": "chromium", "path": str(broken)}],
                     now=NOW)
    assert out.sources[0].error and len(out.sources[0].attempts) == 5
    assert not list((paths.cache / "history").iterdir())
    assert opened
    for connection in opened:
        try:
            connection.execute("SELECT 1")
            raise AssertionError("polaczenie nie zostalo zamkniete")
        except sqlite3.ProgrammingError:
            pass


def test_orphaned_copies_are_removed_at_start(sandbox):
    orphan = paths.cache_dir("history") / "deadbeef"
    orphan.mkdir()
    (orphan / "History").write_bytes(b"prywatne dane")
    tools.call("browser_history", sources=[], now=NOW)
    assert not orphan.exists()


def test_subframes_redirects_and_embeds_are_not_counted(sandbox):
    import sqlite3

    chrome = make_chromium_history(sandbox / "t" / "History", [
        ("https://www.netflix.com/browse", days_ago(1)),
        ("https://ads.example.com/frame", days_ago(1)),
        ("https://netflix.com/", days_ago(1)),
        ("https://www.netflix.com/title/1", days_ago(1)),
    ])
    conn = sqlite3.connect(chrome)
    conn.execute("ALTER TABLE visits ADD COLUMN transition INTEGER")
    link, auto_subframe = 0, 3
    start, end, server_redirect = 0x10000000, 0x20000000, -0x80000000
    for visit_id, value in [(1, link | start | end), (2, auto_subframe | start | end),
                            (3, link | start), (4, server_redirect | link | end)]:
        conn.execute("UPDATE visits SET transition = ? WHERE id = ?", (value, visit_id))
    conn.commit()
    conn.close()
    firefox = make_firefox_history(sandbox / "f" / "places.sqlite", [
        ("https://open.spotify.com/", days_ago(1)), ("https://embed.example.com/", days_ago(1)),
    ])
    conn = sqlite3.connect(firefox)
    conn.execute("ALTER TABLE moz_historyvisits ADD COLUMN visit_type INTEGER")
    conn.execute("UPDATE moz_historyvisits SET visit_type = CASE id WHEN 1 THEN 1 ELSE 4 END")
    conn.commit()
    conn.close()

    out = tools.call("browser_history", sources=[
        {"browser": "Chrome", "kind": "chromium", "path": str(chrome)},
        {"browser": "Firefox", "kind": "firefox", "path": str(firefox)},
    ], now=NOW)
    assert sorted(v.path for v in out.visits) == ["/", "/browse", "/title/1"]
    assert [s.filtered for s in out.sources] == [2, 1]


def test_browser_name_matches_whole_path_segments():
    from pathlib import Path

    from tools.scripts.browser_history import browser_name, known_browser

    home = Path("C:/Users/Marcin")
    firefox = home / "AppData/Roaming/Mozilla/Firefox/Profiles/x.default/places.sqlite"
    assert browser_name(firefox, "firefox") == "Firefox"
    assert browser_name(Path("C:/Users/Zenon/AppData/Roaming/Mozilla/Firefox/Profiles/a/places.sqlite")) == "Firefox"
    assert known_browser(Path("C:/Users/Marcin/AppData/Local/SomeApp/User Data/Default/History"), "chromium") is None
    assert browser_name(Path("C:/x/AppData/Roaming/Opera Software/Opera GX Stable/History")) == "Opera GX"
    assert browser_name(Path("C:/x/AppData/Local/Microsoft/Edge/User Data/Default/History")) == "Edge"


def test_report_lists_attempts_and_sizes(sandbox):
    from tools.scripts.browser_history import report_text

    chrome = make_chromium_history(sandbox / "r" / "History", [("https://www.netflix.com/", days_ago(1))])
    out = tools.call("browser_history", sources=[{"browser": "Chrome", "kind": "chromium", "path": str(chrome)}],
                     now=NOW)
    text = report_text(out)
    assert "1 wizyt" in text and "kopia współdzielona: OK" in text and "rozmiar:" in text
