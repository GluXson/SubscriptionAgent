"""History export through the browser (Brave, Edge, Vivaldi) - without reading database files.

How it works:
1. A list of installed browsers that support --load-extension; the system default browser
   is labelled "(default)" and is the only one preselected. Chrome is not on the list - Google
   removed --load-extension from Chrome-branded builds.
2. The browser must be closed (otherwise the new window goes to the running process and ignores
   --load-extension) - the UI closes it, with the user's consent.
3. The app writes the extension to cache/history_export/<random>, starts a local receiver on
   127.0.0.1 (random port) and opens the browser on a consent page. Clicking "Allow and send"
   sends the visits (host + path, no parameters) only to that receiver; a one-time
   code and the extension's Origin header are required. Nothing is installed permanently.
4. Visits are fetched in parallel batches; frames (auto/manual_subframe) are skipped.
"""

from __future__ import annotations

import json
import os
import platform
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pydantic import BaseModel, Field

from core.models import Visit
from core.paths import paths
from core.settings import get_settings
from tools.hooks.progress import report

NAME = "history_export"
LABEL = "Browser history export"
CRITICAL = False

MAX_BODY = 200_000_000
CANCEL = threading.Event()


class BrowserSpec(BaseModel):
    name: str
    process: str
    windows: list[str] = Field(default_factory=list)
    unix: list[str] = Field(default_factory=list)
    mac: list[str] = Field(default_factory=list)


BROWSERS = [
    BrowserSpec(name="Brave", process="brave",
                windows=[r"BraveSoftware\Brave-Browser\Application\brave.exe"],
                unix=["brave-browser", "brave", "brave-browser-stable"],
                mac=["/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"]),
    BrowserSpec(name="Edge", process="msedge",
                windows=[r"Microsoft\Edge\Application\msedge.exe"],
                unix=["microsoft-edge", "microsoft-edge-stable"],
                mac=["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]),
    BrowserSpec(name="Vivaldi", process="vivaldi",
                windows=[r"Vivaldi\Application\vivaldi.exe"],
                unix=["vivaldi", "vivaldi-stable"],
                mac=["/Applications/Vivaldi.app/Contents/MacOS/Vivaldi"]),
]
PROGIDS = {"ChromeHTML": "Chrome", "MSEdgeHTM": "Edge", "BraveHTML": "Brave", "OperaHTML": "Opera",
           "OperaGXStable": "Opera GX", "VivaldiHTM": "Vivaldi", "FirefoxURL": "Firefox"}
DESKTOP = {"brave": "Brave", "edge": "Edge", "vivaldi": "Vivaldi", "chrome": "Chrome", "chromium": "Chromium",
           "firefox": "Firefox", "opera": "Opera"}


class BrowserOption(BaseModel):
    name: str
    exe: str
    process: str
    default: bool = False
    selected: bool = False

    @property
    def label(self) -> str:
        return f"{self.name} (default)" if self.default else self.name


def default_browser() -> str | None:
    """Name of the system default browser (may be outside the list, e.g. Chrome) or None."""
    system = platform.system()
    if system == "Windows":
        try:
            import winreg

            key = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                prog_id = winreg.QueryValueEx(handle, "ProgId")[0]
        except OSError:
            return None
        return next((name for prefix, name in PROGIDS.items() if prog_id.startswith(prefix)), None)
    if system == "Linux":
        try:
            desktop = subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True,
                                     text=True, timeout=5).stdout.strip().lower()
        except (OSError, subprocess.SubprocessError):
            return None
        return next((name for key, name in DESKTOP.items() if key in desktop), None)
    return None


def find_exe(spec: BrowserSpec) -> Path | None:
    system = platform.system()
    if system == "Windows":
        bases = [os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
        for base in bases:
            for rel in spec.windows:
                if base and (Path(base) / rel).is_file():
                    return Path(base) / rel
        return None
    if system == "Darwin":
        return next((Path(p) for p in spec.mac if Path(p).is_file()), None)
    found = next((shutil.which(cmd) for cmd in spec.unix if shutil.which(cmd)), None)
    return Path(found) if found else None


def installed_browsers() -> list[BrowserOption]:
    """Installed browsers with export support. Exactly one has selected=True: the default one or, when the default
    is not on the list - the first one."""
    default = default_browser()
    options = [BrowserOption(name=spec.name, exe=str(exe), process=spec.process, default=spec.name == default)
               for spec in BROWSERS if (exe := find_exe(spec))]
    if options:
        chosen = next((o for o in options if o.default), options[0])
        chosen.selected = True
    return options


def running_pids(process: str) -> list[int]:
    try:
        import psutil
    except ImportError:
        return []
    names = {process.lower(), f"{process.lower()}.exe"}
    pids = []
    for proc in psutil.process_iter(["name"]):
        if (proc.info["name"] or "").lower() in names:
            pids.append(proc.pid)
    return sorted(pids)


MANIFEST = {
    "manifest_version": 3, "name": "SubscriptionAgent Exporter", "version": "0.3",
    "permissions": ["history"], "host_permissions": ["http://127.0.0.1/*"],
    "background": {"service_worker": "background.js"},
    "content_scripts": [{"matches": ["http://127.0.0.1/*"], "js": ["content.js"], "run_at": "document_idle"}],
}
CONTENT_JS = """window.addEventListener('message', async (e) => {
  if (e.source !== window || !e.data || e.data.type !== 'SA_APPROVE') return;
  let r;
  try { r = await chrome.runtime.sendMessage({type: 'export', code: e.data.code, days: e.data.days}); }
  catch (err) { r = {ok: false, error: String(err)}; }
  window.postMessage({type: 'SA_RESULT', result: r}, '*');
});
window.postMessage({type: 'SA_READY'}, '*');
"""
BACKGROUND_JS = """const BASE = 'http://127.0.0.1:__PORT__';
const SKIP = new Set(['auto_subframe', 'manual_subframe']);
chrome.runtime.onMessage.addListener((msg, sender, send) => {
  if (msg.type !== 'export' || !sender.url || !sender.url.startsWith(BASE + '/consent')) return;
  run(msg).then(send).catch(e => send({ok: false, error: String(e)}));
  return true;
});
async function run({code, days}) {
  const since = Date.now() - days * 864e5;
  const items = await chrome.history.search({text: '', startTime: since, maxResults: 1000000});
  const pages = [];
  for (const it of items) {
    let u; try { u = new URL(it.url); } catch { continue; }
    if (u.protocol === 'http:' || u.protocol === 'https:') pages.push([it.url, u]);
  }
  const visits = [];
  let skipped = 0;
  for (let i = 0; i < pages.length; i += 50) {
    const batch = pages.slice(i, i + 50);
    const all = await Promise.all(batch.map(([url]) => chrome.history.getVisits({url})));
    all.forEach((vs, j) => {
      const u = batch[j][1];
      for (const v of vs) {
        if (v.visitTime < since) continue;
        if (SKIP.has(v.transition)) { skipped++; continue; }
        visits.push({host: u.hostname.toLowerCase(), path: (u.pathname || '/').toLowerCase().slice(0, 120),
                     ts: v.visitTime});
      }
    });
  }
  const r = await fetch(BASE + '/history', {method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Code': code},
    body: JSON.stringify({pages: pages.length, skipped, visits})});
  return {ok: r.ok, status: r.status, count: visits.length};
}
"""
PAGE = """<!doctype html><meta charset="utf-8"><title>SubscriptionAgent</title>
<body style="font:16px sans-serif;max-width:560px;margin:60px auto;background:#1e2124;color:#e5e7eb">
<h2>SubscriptionAgent asks for access to your history</h2>
<p>The addresses of pages visited in the last __DAYS__ days will be read (without query parameters).
The data goes only to the application on this computer (127.0.0.1).</p>
<button id="ok" disabled style="padding:12px 20px;font-size:16px">Allow and send</button>
<p id="s">Connecting to the exporter…</p>
<script>
const CODE = "__CODE__";
const btn = document.getElementById('ok'), s = document.getElementById('s');
window.addEventListener('message', (e) => {
  if (e.source !== window || !e.data) return;
  if (e.data.type === 'SA_READY') { btn.disabled = false; s.textContent = 'Exporter ready.'; }
  if (e.data.type === 'SA_RESULT') {
    const r = e.data.result || {};
    s.textContent = r.ok ? 'Done! Visits sent: ' + r.count + '. You can close this tab.'
                         : 'Error: ' + JSON.stringify(r);
  }
});
btn.onclick = () => { btn.disabled = true; s.textContent = 'Fetching history… (this may take a moment)';
  window.postMessage({type: 'SA_APPROVE', code: CODE, days: __DAYS__}, '*'); };
</script>"""


def write_extension(folder: Path, port: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps(MANIFEST, indent=2), encoding="utf-8")
    (folder / "background.js").write_text(BACKGROUND_JS.replace("__PORT__", str(port)), encoding="utf-8")
    (folder / "content.js").write_text(CONTENT_JS, encoding="utf-8")


class Receiver:
    """Local receiver: GET /consent (consent page), POST /history (only from the extension, with the code)."""

    def __init__(self, code: str, days: int):
        self.code, self.days, self.data, self.event = code, days, None, threading.Event()
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, status, body, ctype="application/json"):
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path.split("?")[0] == "/consent":
                    page = PAGE.replace("__CODE__", receiver.code).replace("__DAYS__", str(receiver.days))
                    return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
                self._send(404, {})

            def _reject(self, status, body):
                # Read (and discard) a small unread body first: on Windows, closing a socket
                # with unread data sends a TCP reset and the client never sees the 403.
                try:
                    size = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    size = 0
                if 0 < size <= 65536:
                    self.rfile.read(size)
                self.close_connection = True
                self._send(status, body)

            def do_POST(self):
                if self.path != "/history" or not self.headers.get("Origin", "").startswith("chrome-extension://"):
                    return self._reject(403, {"error": "origin"})
                if not secrets.compare_digest(self.headers.get("X-Code", ""), receiver.code):
                    return self._reject(403, {"error": "kod"})
                size = int(self.headers.get("Content-Length") or 0)
                if not 0 < size <= MAX_BODY:
                    return self._send(413, {"error": "size"})
                try:
                    data = json.loads(self.rfile.read(size))
                except ValueError:
                    return self._send(400, {"error": "json"})
                if not isinstance(data, dict) or not isinstance(data.get("visits"), list):
                    return self._send(400, {"error": "format"})
                receiver.data = data
                receiver.event.set()
                self._send(200, {"ok": True})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @property
    def consent_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/consent"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def launch(exe: str, extension: Path, url: str) -> None:
    flags = 0
    if platform.system() == "Windows":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([exe, f"--load-extension={extension}", url], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
                     start_new_session=platform.system() != "Windows")


def to_visits(data: dict, browser: str) -> tuple[list[Visit], int]:
    visits, bad = [], 0
    for item in data.get("visits", []):
        try:
            visits.append(Visit(host=str(item["host"]).lower(), path=str(item.get("path") or "/")[:120],
                                ts=datetime.fromtimestamp(float(item["ts"]) / 1000, tz=timezone.utc),
                                browser=browser))
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            bad += 1
    return visits, bad


def clean_orphans() -> None:
    folder = paths.cache / "history_export"
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)


def cancel() -> None:
    """Cancels waiting for consent (called from the UI)."""
    CANCEL.set()


class Input(BaseModel):
    browser: str
    exe: str
    days: int | None = None
    timeout_s: float = 300.0


class Output(BaseModel):
    browser: str
    visits: list[Visit] = Field(default_factory=list)
    received: bool = False
    timed_out: bool = False
    cancelled: bool = False
    pages: int = 0
    skipped: int = 0
    error: str = ""


def run(inp: Input) -> Output:
    CANCEL.clear()
    clean_orphans()
    days = inp.days or get_settings().history.since_days
    out = Output(browser=inp.browser)
    extension = paths.cache_dir("history_export") / uuid.uuid4().hex[:8]
    receiver = Receiver(secrets.token_hex(16), days)
    try:
        write_extension(extension, receiver.port)
        report(f"Starting {inp.browser} with the exporter…", NAME)
        try:
            launch(inp.exe, extension, receiver.consent_url)
        except OSError as error:
            out.error = f"Could not start {inp.browser}: {error}"
            return out
        deadline = time.monotonic() + inp.timeout_s
        while not receiver.event.wait(0.25):
            if CANCEL.is_set():
                out.cancelled = True
                return out
            if time.monotonic() > deadline:
                out.timed_out = True
                out.error = (f"No data from {inp.browser}. If the tab shows \"Connecting to the exporter…\", "
                             "this browser version did not load the extension.")
                return out
        out.received = True
        out.visits, bad = to_visits(receiver.data, inp.browser)
        out.pages = int(receiver.data.get("pages") or 0)
        out.skipped = int(receiver.data.get("skipped") or 0) + bad
        return out
    finally:
        receiver.stop()
        shutil.rmtree(extension, ignore_errors=True)
