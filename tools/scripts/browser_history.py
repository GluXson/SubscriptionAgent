"""Odczyt historii przegladarek (Chrome, Edge, Brave, Opera, Vivaldi, Yandex, Arc, Firefox i pochodne).

Jak to dziala:
1. Wykrywanie baz: sciezki z config/settings.toml (z * w nazwach) + glebokie przeszukanie katalogow
   aplikacji uzytkownika (AppData / ~/.config / Library). Zrodla z przeszukania, ktorych nie da sie
   przypisac do znanej przegladarki, sa oznaczone jako obce (foreign) - ich bledy nie blokuja przebiegu.
2. Kopia pliku + -wal + -journal surowym odczytem z pelnym wspoldzieleniem (FILE_SHARE_READ|WRITE|DELETE).
   shutil.copy2 w Pythonie 3.12 na Windows uzywa CopyFile2, ktore na pliku otwartym przez przegladarke
   konczy sie WinError 32. Zerowany moze byc tylko region blokad SQLite (strona od 0x40000000) -
   kazda inna blokada zakresu to blad i ponowienie.
3. Kopia jest otwierana zwyklym sqlite3.connect (SQLite odtwarza WAL/journal na kopii), a cale zapytanie
   wykonuje sie w petli ponowien (do 3 razy). Potem: kopia przez API SQLite (mode=ro), odczyt immutable=1.
4. Blokada = tylko winerror 32/33 albo "database is locked". Wtedy Restart Manager (Windows) mowi,
   KTORY proces trzyma plik. Kazdy inny blad to zwykly blad odczytu - zamykanie przegladarki nic nie da.
5. Pomijane sa wizyty, ktorych uzytkownik nie widzial: ramki (subframe), posrednie przekierowania,
   osadzenia i pobrania. Zapisujemy tylko host i sciezke (bez parametrow zapytania).
6. Kopie w cache/history sa usuwane w finally, a osierocone - na poczatku kazdego odczytu.
7. Kazdy plik ma raport (rozmiar, metoda, proby, blad, kto blokuje) - logs/history_report.txt.
"""

from __future__ import annotations

import os
import platform
import shutil
import sqlite3
import time
import traceback
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from core.models import Visit
from core.paths import expand, paths
from core.settings import get_settings
from core.tracing import log_event
from tools.hooks.progress import report
from tools.scripts._windows import ERROR_LOCK_VIOLATION, ERROR_SHARING_VIOLATION, locking_processes, open_shared

NAME = "browser_history"
LABEL = "Odczyt historii przeglądarek"
CRITICAL = True

CHROMIUM_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
SQLITE_HEADER = b"SQLite format 3\x00"


class Source(BaseModel):
    browser: str
    kind: Literal["chromium", "firefox"]
    path: str
    foreign: bool = False


class Input(BaseModel):
    sources: list[Source] | None = None
    since_days: int | None = None
    now: datetime | None = None
    deep_scan: bool = True


class SourceReport(BaseModel):
    browser: str
    path: str
    foreign: bool = False
    visits: int = 0
    skipped: int = 0
    filtered: int = 0
    method: str = ""
    error: str = ""
    locked: bool = False
    locked_by: list[str] = Field(default_factory=list)
    locked_pids: list[int] = Field(default_factory=list)
    size_mb: float | None = None
    modified: str = ""
    attempts: list[str] = Field(default_factory=list)


class Output(BaseModel):
    visits: list[Visit] = Field(default_factory=list)
    read: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    sources: list[SourceReport] = Field(default_factory=list)
    searched: list[str] = Field(default_factory=list)
    since_days: int = 0


def _seq(*parts: str):
    return lambda segs: any(segs[i:i + len(parts)] == list(parts) for i in range(len(segs)))


def _seg(*names: str, prefix: bool = False):
    if prefix:
        return lambda segs: any(s.startswith(n) for s in segs for n in names)
    return lambda segs: any(s in names for s in segs)


CHROMIUM_NAMES = [
    (_seq("google", "chrome beta"), "Chrome Beta"), (_seq("google", "chrome sxs"), "Chrome Canary"),
    (_seq("google", "chrome dev"), "Chrome Dev"), (_seq("google", "chrome"), "Chrome"),
    (_seg("google-chrome-beta"), "Chrome Beta"), (_seg("google-chrome"), "Chrome"),
    (_seq("microsoft", "edge"), "Edge"), (_seg("microsoft edge"), "Edge"),
    (_seg("microsoft-edge", prefix=True), "Edge"), (_seg("bravesoftware"), "Brave"),
    (_seg("opera gx", prefix=True), "Opera GX"), (_seg("opera", "opera stable", "opera software"), "Opera"),
    (_seg("vivaldi"), "Vivaldi"), (_seg("yandex", "yandexbrowser"), "Yandex"),
    (_seg("thebrowsercompany.arc", prefix=True), "Arc"), (_seg("arc"), "Arc"),
    (_seg("chromium"), "Chromium"), (_seg("thorium"), "Thorium"),
]
FIREFOX_NAMES = [
    (_seg("librewolf"), "LibreWolf"), (_seg("waterfox"), "Waterfox"), (_seg("floorp"), "Floorp"),
    (_seg("zen"), "Zen"), (_seg("mozilla.firefox", prefix=True), "Firefox"),
    (_seg("mozilla", "firefox"), "Firefox"),
]
SKIP_DIRS = {"cache", "code cache", "gpucache", "temp", "tmp", "crashpad", "crashdumps", "node_modules",
             "service worker", "indexeddb", "extensions", "blob_storage", "local storage", "session storage",
             "shadercache", "grshadercache", "dawncache", "webstorage", "storage", "logs", "pip", "npm-cache",
             "ebwebview", "pywebview", "subscriptionagent"}


def _segments(path: Path) -> list[str]:
    """Segmenty sciezki ponizej katalogu domowego (nazwa uzytkownika nie bierze udzialu w dopasowaniu)."""
    try:
        path = path.relative_to(Path.home())
    except ValueError:
        pass
    return [part.lower() for part in path.parts[:-1]]


def known_browser(path: Path, kind: str | None = None) -> str | None:
    segs = _segments(path)
    rules = CHROMIUM_NAMES if kind == "chromium" else FIREFOX_NAMES if kind == "firefox" else (
        CHROMIUM_NAMES + FIREFOX_NAMES)
    return next((name for match, name in rules if match(segs)), None)


def browser_name(path: Path, kind: str | None = None) -> str:
    return known_browser(path, kind) or path.parent.parent.name


def _source(path: Path, kind: Literal["chromium", "firefox"], scanned: bool) -> Source:
    known = known_browser(path, kind)
    return Source(browser=f"{known or path.parent.parent.name} ({path.parent.name})", kind=kind,
                  path=str(path), foreign=scanned and known is None)


def _is_sqlite(path: Path) -> bool:
    try:
        with open_shared(path) as file:
            return file.read(16) == SQLITE_HEADER
    except OSError as error:
        return is_lock_error(error)


def _chromium_profiles(base: Path) -> list[Path]:
    candidates = [base / "History", base / "Default" / "History", *sorted(base.glob("Profile */History")),
                  *sorted(base.glob("Guest Profile/History"))]
    return [c for c in candidates if c.is_file()]


def configured_sources() -> list[Source]:
    sources: list[Source] = []
    for key, raw in get_settings().browsers_for_this_os().items():
        pattern = expand(raw)
        bases = [pattern] if "*" not in str(pattern) else [Path(p) for p in sorted(
            Path(pattern.anchor).glob(str(pattern.relative_to(pattern.anchor))))]
        for base in bases:
            if not base.is_dir():
                continue
            if key.startswith("firefox"):
                sources += [_source(db, "firefox", False) for db in sorted(base.glob("*/places.sqlite"))]
            else:
                sources += [_source(db, "chromium", False) for db in _chromium_profiles(base)]
    return sources


def scan_roots() -> list[Path]:
    home = Path.home()
    system = platform.system()
    if system == "Windows":
        roots = [os.environ.get("LOCALAPPDATA", ""), os.environ.get("APPDATA", "")]
    elif system == "Darwin":
        roots = [str(home / "Library" / "Application Support")]
    else:
        roots = [str(home / ".config"), str(home / ".mozilla"), str(home / "snap"), str(home / ".var" / "app")]
    return [Path(r) for r in roots if r and Path(r).is_dir()]


def deep_scan(roots: list[Path], max_depth: int = 8, budget_s: float = 6.0) -> list[Source]:
    """Szuka plikow History (profil Chromium) i places.sqlite (profil Firefoksa) w katalogach aplikacji."""
    found: list[Source] = []
    deadline = time.monotonic() + budget_s
    stack = [(root, 0) for root in roots]
    while stack and time.monotonic() < deadline:
        folder, depth = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        names = {e.name for e in entries}
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if depth < max_depth and entry.name.lower() not in SKIP_DIRS:
                        stack.append((Path(entry.path), depth + 1))
                    continue
            except OSError:
                continue
            path = Path(entry.path)
            if entry.name == "History" and "Preferences" in names and _is_sqlite(path):
                found.append(_source(path, "chromium", True))
            elif entry.name == "places.sqlite" and _is_sqlite(path):
                found.append(_source(path, "firefox", True))
    return found


def discover_sources(deep: bool = True) -> tuple[list[Source], list[str]]:
    sources = configured_sources()
    searched = []
    if deep:
        roots = scan_roots()
        searched = [str(r) for r in roots]
        sources += deep_scan(roots)
    unique: dict[str, Source] = {}
    for source in sources:
        key = os.path.normcase(os.path.realpath(source.path))
        unique.setdefault(key, source)
    return list(unique.values()), searched


TABLES = {
    "chromium": ("visits", "transition", (
        "SELECT urls.url, visits.visit_time, {extra} FROM visits JOIN urls ON visits.url = urls.id "
        "WHERE visits.visit_time > ?")),
    "firefox": ("moz_historyvisits", "visit_type", (
        "SELECT p.url, v.visit_date, {extra} FROM moz_historyvisits v JOIN moz_places p ON v.place_id = p.id "
        "WHERE v.visit_date > ?")),
}

CHROMIUM_SUBFRAMES = {3, 4}
CHAIN_START, CHAIN_END = 0x10000000, 0x20000000
REDIRECTS = 0x40000000 | 0x80000000
FIREFOX_HIDDEN = {4, 7, 8}


def _query(connection: sqlite3.Connection, kind: str) -> str:
    table, column, sql = TABLES[kind]
    columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
    prefix = "visits." if kind == "chromium" else "v."
    return sql.format(extra=prefix + column if column in columns else "NULL")


def seen_by_user(kind: str, value: int | None) -> bool:
    """False dla wizyt, ktorych uzytkownik nie ogladal: ramki, posrednie przekierowania, osadzenia, pobrania."""
    if value is None:
        return True
    if kind == "firefox":
        return value not in FIREFOX_HIDDEN
    value &= 0xFFFFFFFF
    if (value & 0xFF) in CHROMIUM_SUBFRAMES:
        return False
    return bool(value & CHAIN_END) or not (value & (CHAIN_START | REDIRECTS))


def _to_raw_time(kind: str, moment: datetime) -> int:
    if kind == "chromium":
        return int((moment - CHROMIUM_EPOCH).total_seconds() * 1_000_000)
    return int(moment.timestamp() * 1_000_000)


def _from_raw_time(kind: str, raw: int) -> datetime:
    if kind == "chromium":
        return CHROMIUM_EPOCH + timedelta(microseconds=raw)
    return datetime.fromtimestamp(raw / 1_000_000, tz=timezone.utc)


def is_lock_error(error: BaseException) -> bool:
    """Blokada pliku przez inny proces: tylko wtedy ma sens Restart Manager i zamykanie przegladarki."""
    if getattr(error, "winerror", None) in (ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION):
        return True
    return isinstance(error, sqlite3.OperationalError) and "database is locked" in str(error).lower()


CHUNK = 1024 * 1024
BLOCK = 4096
PENDING_BYTE = 0x40000000
LOCK_REGION = range(PENDING_BYTE, PENDING_BYTE + 512)
RETRY_DELAY_S = 0.4


def _lock_violation(error: OSError) -> bool:
    return ERROR_LOCK_VIOLATION in (getattr(error, "winerror", None), error.errno)


def _in_lock_region(start: int, length: int) -> bool:
    return start < LOCK_REGION.stop and start + length > LOCK_REGION.start


def shared_copy(src: Path, dst: Path) -> None:
    """Kopia bajt po bajcie z pelnym wspoldzieleniem.

    Dzialajaca przegladarka blokuje (LockFileEx) bajty blokad SQLite od 0x40000000 - strona z nimi
    nie zawiera danych. Gdy odczyt fragmentu sie nie uda, fragment jest czytany po 4 KB od dokladnej
    pozycji; zerami wypelniane sa tylko bloki w regionie blokad SQLite, kazda inna blokada to blad.
    """
    try:
        source = open_shared(src)
    except OSError:
        source = open(src, "rb")
    with source, open(dst, "wb") as target:
        size = os.fstat(source.fileno()).st_size
        position = 0
        while True:
            try:
                chunk = source.read(CHUNK)
            except OSError as error:
                if not _lock_violation(error):
                    raise
                end = min(position + CHUNK, size)
                while position < end:
                    source.seek(position)
                    length = min(BLOCK, end - position)
                    try:
                        block = source.read(length)
                    except OSError as inner:
                        if not _lock_violation(inner) or not _in_lock_region(position, length):
                            raise
                        block = b"\0" * length
                    if not block:
                        break
                    target.write(block)
                    position += len(block)
                source.seek(position)
                continue
            if not chunk:
                break
            target.write(chunk)
            position += len(chunk)


def _copy_with_sidecars(db: Path, folder: Path) -> Path:
    target = folder / db.name
    shared_copy(db, target)
    for suffix in ("-wal", "-journal"):
        side = db.with_name(db.name + suffix)
        if side.is_file():
            try:
                shared_copy(side, folder / side.name)
            except OSError:
                pass
    return target


def _new_copy_dir() -> Path:
    folder = paths.cache_dir("history") / uuid.uuid4().hex[:8]
    folder.mkdir(parents=True)
    return folder


def _run_query(connection: sqlite3.Connection, kind: str, since_raw: int) -> list[tuple]:
    return connection.execute(_query(connection, kind), (since_raw,)).fetchall()


def _fetch(db: Path, kind: str, since_raw: int, attempts: list[str]) -> tuple[list[tuple], str]:
    """Wszystkie wiersze z kopii bazy. Kolejno: kopia wspoldzielona (do 3 prob - przegladarka moze akurat
    pisac), kopia przez API SQLite, odczyt 'immutable'. Polaczenia sa zawsze zamykane, a kopie usuwane."""
    errors: list[BaseException] = []
    for attempt in range(3):
        folder = _new_copy_dir()
        connection = None
        try:
            connection = sqlite3.connect(_copy_with_sidecars(db, folder))
            rows = _run_query(connection, kind, since_raw)
            attempts.append("kopia współdzielona: OK")
            return rows, "kopia współdzielona"
        except (OSError, sqlite3.Error) as error:
            errors.append(error)
            attempts.append(f"kopia współdzielona: {type(error).__name__}: {error}")
            if is_lock_error(error):
                break
            if attempt < 2:
                time.sleep(RETRY_DELAY_S)
        finally:
            if connection is not None:
                connection.close()
            shutil.rmtree(folder, ignore_errors=True)

    uri = db.resolve().as_uri()
    folder = _new_copy_dir()
    source = backup = None
    try:
        source = sqlite3.connect(f"{uri}?mode=ro", uri=True, timeout=2)
        backup = sqlite3.connect(folder / db.name)
        source.backup(backup)
        rows = _run_query(backup, kind, since_raw)
        attempts.append("kopia przez SQLite: OK")
        return rows, "kopia przez SQLite"
    except sqlite3.Error as error:
        errors.append(error)
        attempts.append(f"kopia przez SQLite: {type(error).__name__}: {error}")
    finally:
        for connection in (source, backup):
            if connection is not None:
                connection.close()
        shutil.rmtree(folder, ignore_errors=True)

    connection = None
    try:
        connection = sqlite3.connect(f"{uri}?immutable=1", uri=True)
        rows = _run_query(connection, kind, since_raw)
        attempts.append("odczyt bezpośredni: OK")
        return rows, "odczyt bezpośredni"
    except sqlite3.Error as error:
        errors.append(error)
        attempts.append(f"odczyt bezpośredni: {type(error).__name__}: {error}")
    finally:
        if connection is not None:
            connection.close()
    raise next((e for e in errors if is_lock_error(e)), errors[0]) from None


def _read(source: Source, since: datetime, report_out: SourceReport) -> list[Visit]:
    db = Path(source.path)
    if not db.is_file():
        raise FileNotFoundError(f"brak pliku {db}")
    try:
        stat = db.stat()
        report_out.size_mb = round(stat.st_size / 1_048_576, 1)
        report_out.modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        pass
    rows, report_out.method = _fetch(db, source.kind, _to_raw_time(source.kind, since), report_out.attempts)

    visits = []
    for url, raw_time, kind_value in rows:
        try:
            if not url or not raw_time or not isinstance(url, str):
                continue
            if not seen_by_user(source.kind, kind_value):
                report_out.filtered += 1
                continue
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                continue
            visits.append(Visit(
                host=parts.hostname.lower(),
                path=(parts.path or "/").lower()[:120],
                ts=_from_raw_time(source.kind, int(raw_time)),
                browser=source.browser,
            ))
        except (ValueError, OverflowError, TypeError):
            report_out.skipped += 1
    report_out.visits = len(visits)
    return visits


def clean_orphans() -> None:
    """Usuwa kopie baz pozostale po przerwanym odczycie (np. po awarii aplikacji)."""
    folder = paths.cache / "history"
    if folder.is_dir():
        for item in folder.iterdir():
            try:
                if item.is_dir():
                    shutil.rmtree(item)
                else:
                    item.unlink()
            except OSError:
                pass


def run(inp: Input) -> Output:
    now = inp.now or datetime.now(timezone.utc)
    since_days = inp.since_days or get_settings().history.since_days
    since = now - timedelta(days=since_days)
    clean_orphans()
    searched: list[str] = []
    if inp.sources is not None:
        sources = inp.sources
    else:
        report("Szukam historii przeglądarek…", NAME)
        sources, searched = discover_sources(inp.deep_scan)

    out = Output(searched=searched, since_days=since_days)
    if not sources:
        out.errors.append("Nie znaleziono historii żadnej obsługiwanej przeglądarki.")
    for source in sources:
        report(f"Czytam historię: {source.browser}", NAME)
        stats = SourceReport(browser=source.browser, path=source.path, foreign=source.foreign)
        out.sources.append(stats)
        try:
            out.visits.extend(_read(source, since, stats))
            out.read.append(source.browser)
        except Exception as error:
            stats.error = f"{type(error).__name__}: {error}"
            stats.locked = is_lock_error(error)
            if stats.locked:
                owners = locking_processes(source.path)
                stats.locked_pids = sorted({pid for pid, _ in owners})
                stats.locked_by = sorted({name for _, name in owners if name})
            log_event("history_source_error", browser=source.browser, path=source.path, locked=stats.locked,
                      foreign=source.foreign, error=stats.error, traceback=traceback.format_exc())
            if stats.locked:
                who = f" (trzyma go: {', '.join(stats.locked_by)})" if stats.locked_by else ""
                out.errors.append(f"{source.browser}: plik historii jest zablokowany przez inny proces{who}.")
            else:
                out.errors.append(f"{source.browser}: nie udało się odczytać historii ({stats.error}).")
    _save_report(out)
    return out


class Outcome(BaseModel):
    """Co pokazac uzytkownikowi po odczycie: none | failed | partial | no_visits | ok."""

    state: Literal["none", "failed", "partial", "no_visits", "ok"]
    good: list[SourceReport] = Field(default_factory=list)
    failed: list[SourceReport] = Field(default_factory=list)
    locked: list[SourceReport] = Field(default_factory=list)


def outcome(out: Output) -> Outcome:
    """Bledy nierozpoznanych aplikacji z glebokiego przeszukania sa pomijane, gdy cos innego sie odczytalo."""
    good = [s for s in out.sources if not s.error]
    relevant = [s for s in out.sources if s.error and not (s.foreign and good)]
    locked = [s for s in relevant if s.locked]
    if not out.sources:
        state = "none"
    elif relevant and not good:
        state = "failed"
    elif relevant:
        state = "partial"
    elif not out.visits:
        state = "no_visits"
    else:
        state = "ok"
    return Outcome(state=state, good=good, failed=relevant, locked=locked)


def report_text(out: Output, running: list[str] | None = None) -> str:
    """Raport diagnostyczny (zwykly tekst) - do pokazania w czacie, skopiowania i zapisania w logs/."""
    lines = [f"Raport odczytu historii – {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
             f"System: {platform.platform()}, Python {platform.python_version()}"]
    if running is not None:
        lines.append("Uruchomione przeglądarki: " + (", ".join(running) or "brak"))
    if out.searched:
        lines.append("Przeszukane katalogi: " + "; ".join(out.searched))
    lines.append(f"Znalezione bazy historii: {len(out.sources)}, wizyt razem: {len(out.visits)}"
                 + (f" (ostatnie {out.since_days} dni)" if out.since_days else ""))
    for item in out.sources:
        lines.append("")
        lines.append(f"* {item.browser}" + (" [nierozpoznana aplikacja]" if item.foreign else ""))
        lines.append(f"  plik: {item.path}")
        if item.size_mb is not None:
            lines.append(f"  rozmiar: {item.size_mb} MB, zmieniony: {item.modified}")
        lines.append(f"  wynik: {item.visits} wizyt" + (f", metoda: {item.method}" if item.method else "")
                     + (f", pominięte wiersze: {item.skipped}" if item.skipped else "")
                     + (f", pominięte ramki/przekierowania: {item.filtered}" if item.filtered else ""))
        if item.error:
            lines.append(f"  błąd: {item.error}")
        if item.locked:
            lines.append("  zablokowany przez: " + (", ".join(f"{n}" for n in item.locked_by) or "nie ustalono")
                         + (f" (PID {', '.join(map(str, item.locked_pids))})" if item.locked_pids else ""))
        for attempt in item.attempts:
            lines.append(f"  - {attempt}")
    for error in out.errors:
        if not any(error.startswith(s.browser) for s in out.sources):
            lines.append(f"! {error}")
    return "\n".join(lines)


def _save_report(out: Output) -> None:
    try:
        paths.logs.mkdir(parents=True, exist_ok=True)
        (paths.logs / "history_report.txt").write_text(report_text(out), encoding="utf-8")
    except OSError:
        pass
