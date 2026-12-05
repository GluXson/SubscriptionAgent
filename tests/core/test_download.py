"""Testy pobierania wieloma polaczeniami (core/download.py) i pobierania modeli z rejestru (llm/registry.py).

Lokalny serwer HTTP: przekierowanie (jak GitHub / rejestr Ollamy -> CDN), zakresy Range, limit predkosci
na polaczenie. Uruchamianie: python -m pytest tests/core
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from core.download import DownloadError, download, sha256_of

DATA = os.urandom(3 * 1024 * 1024 + 123)
SMALL = b'{"model_format":"gguf"}'
DIGEST = "sha256:" + hashlib.sha256(DATA).hexdigest()
SMALL_DIGEST = "sha256:" + hashlib.sha256(SMALL).hexdigest()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    ranges = True
    rate = 4e6
    requests_seen: list[str] = []

    def log_message(self, *args):
        pass

    def _send(self, code: int, body: bytes = b"", headers: dict | None = None) -> None:
        self.send_response(code)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        Handler.requests_seen.append(self.path)
        if self.path.startswith("/redirect/"):
            return self._send(307, headers={"Location": "/files/" + self.path.split("/", 2)[2]})
        if self.path == "/v2/library/test/manifests/1b":
            manifest = {"config": {"digest": SMALL_DIGEST, "size": len(SMALL)},
                        "layers": [{"digest": DIGEST, "size": len(DATA)}]}
            return self._send(200, json.dumps(manifest).encode(), {"Content-Type": "application/json"})
        if "/blobs/" in self.path:
            name = "data" if self.path.endswith(DIGEST) else "small"
            return self._send(307, headers={"Location": f"/files/{name}"})
        data = DATA if self.path.endswith("data") else SMALL
        start, end, code = 0, len(data) - 1, 200
        match = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if match and Handler.ranges:
            start = int(match.group(1))
            end = min(int(match.group(2) or end), len(data) - 1)
            code = 206
        body = data[start:end + 1]
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
        self.end_headers()
        began = time.monotonic()
        for offset in range(0, len(body), 65536):
            self.wfile.write(body[offset:offset + 65536])
            ahead = (offset + 65536) / Handler.rate - (time.monotonic() - began)
            if ahead > 0:
                time.sleep(ahead)


@pytest.fixture
def server():
    Handler.ranges, Handler.requests_seen = True, []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


@pytest.fixture
def tmp_path():
    import shutil
    import tempfile

    folder = Path(tempfile.mkdtemp(prefix="dl_"))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def test_parallel_is_faster_and_verified(server, tmp_path):
    import core.download as dl

    old = dl.PIECE
    dl.PIECE = 256 * 1024
    try:
        started = time.monotonic()
        download(f"{server}/redirect/data", tmp_path / "one", connections=1, sha256=DIGEST[7:])
        single = time.monotonic() - started
        started = time.monotonic()
        seen = []
        download(f"{server}/redirect/data", tmp_path / "many", connections=8, sha256=DIGEST[7:],
                 on_progress=lambda done, total, speed: seen.append((done, total)))
        parallel = time.monotonic() - started
    finally:
        dl.PIECE = old
    assert (tmp_path / "many").read_bytes() == DATA
    assert parallel < single / 2.5, (single, parallel)
    assert seen and seen[-1] == (len(DATA), len(DATA))
    assert not list(tmp_path.glob("*.part*"))


def test_server_without_ranges_falls_back_to_single_stream(server, tmp_path):
    Handler.ranges = False
    download(f"{server}/files/data", tmp_path / "x", sha256=DIGEST[7:])
    assert sha256_of(tmp_path / "x") == DIGEST[7:]


def test_wrong_checksum_removes_file(server, tmp_path):
    with pytest.raises(DownloadError):
        download(f"{server}/files/data", tmp_path / "bad", sha256="0" * 64)
    assert not (tmp_path / "bad").exists() and not (tmp_path / "bad.part").exists()


def test_resume_after_interruption(server, tmp_path):
    import core.download as dl

    old = dl.PIECE
    dl.PIECE = 256 * 1024
    try:
        cancel = threading.Event()
        threading.Timer(0.4, cancel.set).start()
        with pytest.raises(DownloadError):
            download(f"{server}/files/data", tmp_path / "r", connections=2, cancel=cancel)
        state = json.loads((tmp_path / "r.part.json").read_text())
        assert state["done"]
        Handler.requests_seen = []
        download(f"{server}/files/data", tmp_path / "r", connections=2, sha256=DIGEST[7:])
        fetched = [p for p in Handler.requests_seen if p.endswith("data")]
        assert len(fetched) < len(DATA) // dl.PIECE + 2
    finally:
        dl.PIECE = old


def test_registry_prefetch_puts_blobs_where_ollama_reads_them(server, tmp_path, monkeypatch):
    from llm import registry

    monkeypatch.setattr(registry, "REGISTRY", server)
    assert registry.split_name("llama3.2:3b") == ("library", "llama3.2", "3b")
    assert registry.split_name("bge-m3") == ("library", "bge-m3", "latest")
    fetched = registry.prefetch("test:1b", tmp_path)
    assert fetched == len(DATA) + len(SMALL)
    assert (tmp_path / "blobs" / DIGEST.replace(":", "-")).read_bytes() == DATA
    assert registry.prefetch("test:1b", tmp_path) == 0
