"""history_export tests: browser list (default selected), receiver, export, timeout and cancellation."""

import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from core.paths import paths
from core.registry import tools


@pytest.fixture
def all_installed(monkeypatch):
    import tools.scripts.history_export as he

    monkeypatch.setattr(he, "find_exe", lambda spec: Path(f"/fake/{spec.process}"))
    return he


def test_default_browser_is_labelled_and_the_only_one_selected(all_installed, monkeypatch):
    monkeypatch.setattr(all_installed, "default_browser", lambda: "Edge")
    options = all_installed.installed_browsers()
    assert [o.label for o in options] == ["Brave", "Edge (default)", "Vivaldi"]
    assert [o.name for o in options if o.selected] == ["Edge"]
    assert [o.name for o in options if o.default] == ["Edge"]


def test_default_outside_the_list_selects_first(all_installed, monkeypatch):
    monkeypatch.setattr(all_installed, "default_browser", lambda: "Chrome")
    options = all_installed.installed_browsers()
    assert [o.name for o in options if o.selected] == ["Brave"]
    assert not any(o.default for o in options) and all("(default)" not in o.label for o in options)


def test_no_supported_browser_gives_empty_list(monkeypatch):
    import tools.scripts.history_export as he

    monkeypatch.setattr(he, "find_exe", lambda spec: None)
    monkeypatch.setattr(he, "default_browser", lambda: "Brave")
    assert he.installed_browsers() == []


def _post(url, body, headers):
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def test_receiver_accepts_only_extension_with_code():
    from tools.scripts.history_export import Receiver

    receiver = Receiver("secretcode", 30)
    try:
        with urllib.request.urlopen(receiver.consent_url, timeout=5) as response:
            page = response.read().decode()
        assert "secretcode" in page and "last 30 days" in page
        url = f"http://127.0.0.1:{receiver.port}/history"
        body = {"visits": []}
        assert _post(url, body, {"X-Code": "secretcode"}) == 403
        assert _post(url, body, {"Origin": "https://evil.example", "X-Code": "secretcode"}) == 403
        assert _post(url, body, {"Origin": "chrome-extension://abc", "X-Code": "wrong"}) == 403
        assert not receiver.event.is_set()
        assert _post(url, {"x": 1}, {"Origin": "chrome-extension://abc", "X-Code": "secretcode"}) == 400
        assert _post(url, body, {"Origin": "chrome-extension://abc", "X-Code": "secretcode"}) == 200
        assert receiver.event.is_set()
    finally:
        receiver.stop()


def test_export_end_to_end_with_simulated_browser(sandbox, monkeypatch):
    import tools.scripts.history_export as he

    seen = {}

    def fake_launch(exe, extension, url):
        seen["exe"], seen["files"] = exe, sorted(p.name for p in extension.iterdir())
        port = url.split(":")[2].split("/")[0]
        assert f"http://127.0.0.1:{port}" in (extension / "background.js").read_text()
        with urllib.request.urlopen(url, timeout=5) as response:
            code = response.read().decode().split('const CODE = "')[1].split('"')[0]
        ts = int(time.time() * 1000) - 86_400_000

        def send():
            _post(f"http://127.0.0.1:{port}/history",
                  {"pages": 2, "skipped": 3, "visits": [
                      {"host": "WWW.Netflix.com", "path": "/browse", "ts": ts},
                      {"host": "open.spotify.com", "path": "/", "ts": ts},
                      {"host": "bad", "ts": "not-a-number"}]},
                  {"Origin": "chrome-extension://abc", "X-Code": code})

        threading.Thread(target=send, daemon=True).start()

    monkeypatch.setattr(he, "launch", fake_launch)
    out = tools.call("history_export", browser="Brave", exe="/fake/brave", days=30, timeout_s=10)
    assert out.received and not out.error
    assert seen == {"exe": "/fake/brave", "files": ["background.js", "content.js", "manifest.json"]}
    assert [(v.host, v.path, v.browser) for v in out.visits] == [
        ("www.netflix.com", "/browse", "Brave"), ("open.spotify.com", "/", "Brave")]
    assert out.pages == 2 and out.skipped == 4
    assert not list((paths.cache / "history_export").iterdir())


def test_timeout_and_cancel_clean_up(sandbox, monkeypatch):
    import tools.scripts.history_export as he

    monkeypatch.setattr(he, "launch", lambda exe, extension, url: None)
    out = tools.call("history_export", browser="Edge", exe="/fake/msedge", timeout_s=0.3)
    assert out.timed_out and not out.received and "Edge" in out.error

    threading.Timer(0.3, he.cancel).start()
    started = time.monotonic()
    out = tools.call("history_export", browser="Edge", exe="/fake/msedge", timeout_s=30)
    assert out.cancelled and time.monotonic() - started < 5
    assert not list((paths.cache / "history_export").iterdir())


def test_launch_failure_is_reported(sandbox, monkeypatch):
    import tools.scripts.history_export as he

    def broken(exe, extension, url):
        raise FileNotFoundError(2, "missing file", exe)

    monkeypatch.setattr(he, "launch", broken)
    out = tools.call("history_export", browser="Vivaldi", exe="/missing/vivaldi", timeout_s=5)
    assert not out.received and "Vivaldi" in out.error
