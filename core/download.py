"""Fast download of large files: many connections at once (HTTP Range requests), resuming, sha256 check.

A single HTTP connection rarely uses the whole link (e.g. 130 Mb/s on a 600 Mb/s link), because servers
and the network limit the speed of a single stream. The file is split into chunks that a dozen or so
threads download at once - each writes its chunk to the right place in the file.

- every chunk goes to the ORIGINAL address (the redirect to the CDN is followed every time),
  so signed links with a short lifetime (GitHub, Cloudflare) do not expire in the meantime,
- an interrupted chunk is retried from the point of interruption (up to 8 attempts),
- progress is saved in <file>.part.json - after an interruption (e.g. closing the app) the download resumes,
- a server without range support -> a plain single-stream download.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from pathlib import Path

import requests

CONNECTIONS = int(os.environ.get("SUBAGENT_DOWNLOAD_CONNECTIONS", "16"))
PIECE = 16 * 1024 * 1024
READ = 1024 * 1024
RETRIES = 8

Progress = Callable[[int, int, float], None]


class DownloadError(RuntimeError):
    pass


def _probe(url: str, headers: dict) -> tuple[int | None, bool]:
    """(size, whether the server supports ranges)."""
    with requests.get(url, headers={**headers, "Range": "bytes=0-0"}, stream=True, timeout=(15, 60)) as response:
        if response.status_code == 206:
            content_range = response.headers.get("Content-Range", "")
            if "/" in content_range and content_range.rsplit("/", 1)[1].isdigit():
                return int(content_range.rsplit("/", 1)[1]), True
        response.raise_for_status()
        length = response.headers.get("Content-Length")
        return (int(length) if length and length.isdigit() and response.status_code == 200 else None), False


class _Speed:
    def __init__(self) -> None:
        self.samples: list[tuple[float, int]] = []

    def update(self, done: int) -> float:
        now = time.monotonic()
        self.samples.append((now, done))
        self.samples = [s for s in self.samples if now - s[0] <= 4.0]
        first_t, first_done = self.samples[0]
        return (done - first_done) / (now - first_t) if now > first_t else 0.0


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url: str, dest: Path, *, size: int | None = None, sha256: str | None = None,
             connections: int = CONNECTIONS, on_progress: Progress | None = None,
             headers: dict | None = None, cancel: threading.Event | None = None) -> Path:
    """Downloads url to dest (atomically: first dest.part). Returns dest."""
    headers = headers or {}
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    state_file = dest.with_name(dest.name + ".part.json")

    total, ranges = _probe(url, headers)
    if size is not None and total is not None and total != size:
        raise DownloadError(f"The server reports size {total}, expected {size}.")
    total = total or size

    if not ranges or not total or connections <= 1:
        _single(url, part, total, headers, on_progress, cancel)
    else:
        _parallel(url, part, state_file, total, headers, connections, on_progress, cancel)

    if total is not None and part.stat().st_size != total:
        raise DownloadError(f"Downloaded {part.stat().st_size} of {total} bytes.")
    if sha256 and sha256_of(part) != sha256.lower():
        part.unlink(missing_ok=True)
        state_file.unlink(missing_ok=True)
        raise DownloadError("The checksum of the downloaded file does not match - the file was deleted.")
    os.replace(part, dest)
    state_file.unlink(missing_ok=True)
    return dest


def _single(url, part, total, headers, on_progress, cancel) -> None:
    speed = _Speed()
    done = 0
    with requests.get(url, headers=headers, stream=True, timeout=(15, 120)) as response:
        response.raise_for_status()
        with open(part, "wb") as out:
            for chunk in response.iter_content(READ):
                if cancel is not None and cancel.is_set():
                    raise DownloadError("Interrupted.")
                out.write(chunk)
                done += len(chunk)
                if on_progress:
                    on_progress(done, total or 0, speed.update(done))


def _parallel(url, part, state_file, total, headers, connections, on_progress, cancel) -> None:
    pieces = [(start, min(start + PIECE, total) - 1) for start in range(0, total, PIECE)]
    finished: set[int] = set()
    if part.is_file() and state_file.is_file():
        try:
            state = json.loads(state_file.read_text())
            if state.get("total") == total and state.get("piece") == PIECE and part.stat().st_size == total:
                finished = set(state.get("done", []))
        except (OSError, ValueError):
            finished = set()
    if not finished or not part.is_file():
        with open(part, "wb") as out:
            out.truncate(total)

    lock = threading.Lock()
    progress = {"done": sum(pieces[i][1] - pieces[i][0] + 1 for i in finished)}
    stop = threading.Event()
    local = threading.local()

    def save_state() -> None:
        try:
            state_file.write_text(json.dumps({"total": total, "piece": PIECE, "done": sorted(finished)}))
        except OSError:
            pass

    def fetch(index: int) -> None:
        start, end = pieces[index]
        session = getattr(local, "session", None)
        if session is None:
            session = local.session = requests.Session()
        written = 0
        for attempt in range(RETRIES):
            if stop.is_set() or (cancel is not None and cancel.is_set()):
                raise DownloadError("Interrupted.")
            try:
                rng = f"bytes={start + written}-{end}"
                with session.get(url, headers={**headers, "Range": rng}, stream=True, timeout=(15, 60)) as response:
                    if response.status_code in (408, 429) or response.status_code >= 500:
                        raise requests.RequestException(f"HTTP {response.status_code}")
                    if response.status_code != 206:
                        raise DownloadError(f"The server answered {response.status_code} instead of 206.")
                    with open(part, "r+b") as out:
                        out.seek(start + written)
                        for chunk in response.iter_content(READ):
                            if stop.is_set() or (cancel is not None and cancel.is_set()):
                                raise DownloadError("Interrupted.")
                            out.write(chunk)
                            written += len(chunk)
                            with lock:
                                progress["done"] += len(chunk)
                if start + written - 1 >= end:
                    with lock:
                        finished.add(index)
                        save_state()
                    return
            except (requests.RequestException, OSError) as error:
                if attempt == RETRIES - 1:
                    raise DownloadError(f"Chunk {index}: {error}") from error
                time.sleep(min(2 ** attempt, 20))
        raise DownloadError(f"Chunk {index} is incomplete.")

    todo = [i for i in range(len(pieces)) if i not in finished]
    speed = _Speed()
    with ThreadPoolExecutor(max_workers=min(connections, max(1, len(todo)))) as pool:
        futures = [pool.submit(fetch, i) for i in todo]
        pending = set(futures)
        while pending:
            done_set, pending = wait(pending, timeout=0.5, return_when=FIRST_EXCEPTION)
            if on_progress:
                with lock:
                    current = progress["done"]
                on_progress(current, total, speed.update(current))
            failed = [f for f in done_set if f.exception() is not None]
            if failed:
                stop.set()
                save_state()
                raise failed[0].exception()
    save_state()


def human(done: int, total: int, speed: float) -> str:
    """'1.23 / 3.20 GB · 45 MB/s'"""
    text = f"{done / 1e9:.2f} / {total / 1e9:.2f} GB" if total else f"{done / 1e9:.2f} GB"
    if speed > 0:
        text += f" · {speed / 1e6:.0f} MB/s"
    return text
