"""SubscriptionAgent launcher - built into SubscriptionAgent.exe (Windows) or SubscriptionAgent (Linux).

It contains no application code. It does three things:
1. finds uv (runtime/uv, then PATH) or downloads it to runtime/uv,
2. `uv sync` - on the first start uv itself downloads Python and the dependencies into runtime/,
3. starts runtime/venv/.../python main.py (without uv when the dependencies did not change) and shows
   a "Starting…" window until the app reports that its window is ready (runtime/ready.flag).

Standard library only, so the executable stays small. Changes in the application code
do not require rebuilding the launcher.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

APP = "SubscriptionAgent"
UV_RELEASES = "https://github.com/astral-sh/uv/releases/latest/download/"
WINDOWS = platform.system() == "Windows"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


ROOT = project_root()
RUNTIME = ROOT / "runtime"
LOGS = ROOT / "logs"
LAUNCHER_LOG = LOGS / "launcher.log"
APP_LOG = LOGS / "app.log"


def has_console() -> bool:
    return bool(sys.stdout) and sys.stdout.isatty()


def log(message: str) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    with LAUNCHER_LOG.open("a", encoding="utf-8") as out:
        out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    if has_console():
        print(message, flush=True)


def tail(path: Path, lines: int = 15) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def show_error(title: str, message: str) -> None:
    log(f"ERROR: {title}\n{message}")
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror(title, message)
        root.destroy()
    except Exception:
        if sys.stderr:
            print(f"{title}\n{message}", file=sys.stderr)


def uv_asset() -> str:
    arch = "aarch64" if platform.machine().lower() in {"arm64", "aarch64"} else "x86_64"
    system = platform.system()
    if system == "Windows":
        return f"uv-{arch}-pc-windows-msvc.zip"
    if system == "Linux":
        return f"uv-{arch}-unknown-linux-gnu.tar.gz"
    if system == "Darwin":
        return f"uv-{arch}-apple-darwin.tar.gz"
    raise RuntimeError(f"Nieobslugiwany system: {system}")


def download_uv(target: Path) -> Path:
    asset = uv_asset()
    log(f"Downloading uv ({asset})…")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / asset
        urllib.request.urlretrieve(UV_RELEASES + asset, archive)
        if asset.endswith(".zip"):
            with zipfile.ZipFile(archive) as package:
                member = next(m for m in package.namelist() if Path(m).name == target.name)
                target.write_bytes(package.read(member))
        else:
            with tarfile.open(archive) as package:
                member = next(m for m in package.getmembers() if m.isfile() and Path(m.name).name == target.name)
                target.write_bytes(package.extractfile(member).read())
    if not WINDOWS:
        target.chmod(0o755)
    return target


def find_uv() -> Path:
    local = RUNTIME / "uv" / ("uv.exe" if WINDOWS else "uv")
    if local.is_file():
        return local
    found = shutil.which("uv")
    if found:
        return Path(found)
    return download_uv(local)


def environment() -> dict[str, str]:
    env = os.environ.copy()
    env.update({
        "UV_PROJECT_ENVIRONMENT": str(RUNTIME / "venv"),
        "UV_PYTHON_INSTALL_DIR": str(RUNTIME / "python"),
        "UV_PYTHON_PREFERENCE": "only-managed",
        "UV_CACHE_DIR": str(ROOT / "cache" / "uv"),
        "PYTHONUTF8": "1",
    })
    return env


READY_FLAG = RUNTIME / "ready.flag"
STAMP = RUNTIME / "venv" / ".subagent-deps"


def deps_hash() -> str:
    import hashlib

    digest = hashlib.sha256()
    for name in ("uv.lock", "pyproject.toml", ".python-version"):
        path = ROOT / name
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def venv_python() -> Path:
    if WINDOWS:
        return RUNTIME / "venv" / "Scripts" / "pythonw.exe"
    return RUNTIME / "venv" / "bin" / "python"


def needs_sync() -> bool:
    return not venv_python().is_file() or not STAMP.is_file() or STAMP.read_text().strip() != deps_hash()


def start(command: list[str], env: dict[str, str], log_file: Path) -> subprocess.Popen:
    log("$ " + " ".join(command))
    if has_console():
        return subprocess.Popen(command, cwd=ROOT, env=env)
    LOGS.mkdir(parents=True, exist_ok=True)
    out = log_file.open("ab")
    return subprocess.Popen(command, cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)


APP_ID = "nicegui.SubscriptionAgent"


def set_app_id() -> None:
    """Windows: own taskbar group (not 'Python'), so the piggy-bank icon is shown."""
    if WINDOWS:
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass


def last_activity(path: Path) -> str:
    """Last line of the uv log - shown below the bar so it is visible that something is happening."""
    for line in reversed(tail(path, 5).splitlines()):
        line = line.strip()
        if line and not line.startswith("$ "):
            line = line.split(" ", 2)[-1] if line[:4].isdigit() else line
            return line if len(line) <= 90 else line[:87] + "…"
    return ""


class Splash:
    """Small window with an 'in progress' bar - visible from clicking the exe until the app window shows."""

    WIDTH, HEIGHT = 500, 170

    def __init__(self, enabled: bool = True) -> None:
        self.root = None
        if not enabled:
            return
        try:
            import tkinter
            from tkinter import ttk

            set_app_id()
            self.root = tkinter.Tk()
            self.root.title(APP)
            x = (self.root.winfo_screenwidth() - self.WIDTH) // 2
            y = (self.root.winfo_screenheight() - self.HEIGHT) // 2
            self.root.geometry(f"{self.WIDTH}x{self.HEIGHT}+{x}+{y}")
            self.root.resizable(False, False)
            self.root.configure(bg="#1e2124")
            wrap = self.WIDTH - 60
            self.label = tkinter.Label(self.root, text="Starting…", bg="#1e2124", fg="#e5e7eb",
                                       font=("Segoe UI", 11), wraplength=wrap, justify="center")
            self.label.pack(pady=(22, 10), padx=20)
            bar = ttk.Progressbar(self.root, mode="indeterminate", length=wrap)
            bar.pack()
            bar.start(12)
            self.detail = tkinter.Label(self.root, text="", bg="#1e2124", fg="#9ca3af",
                                        font=("Segoe UI", 9), wraplength=wrap, justify="center")
            self.detail.pack(pady=(8, 0), padx=20)
            icon = ROOT / "launcher" / "icon.ico"
            if WINDOWS and icon.is_file():
                self.root.iconbitmap(default=str(icon))
            self.root.update()
        except Exception:
            self.root = None

    def wait(self, text: str, done, detail=None) -> None:
        """Shows the text (and optionally a detail from detail()) until done() returns True."""
        if self.root is None:
            while not done():
                time.sleep(0.2)
            return
        self.label.config(text=text)
        last = 0.0
        while not done():
            if detail is not None and time.monotonic() - last > 0.5:
                self.detail.config(text=detail())
                last = time.monotonic()
            self.root.update()
            time.sleep(0.05)
        self.detail.config(text="")

    def close(self) -> None:
        if self.root is not None:
            self.root.destroy()
            self.root = None


def main() -> int:
    args = sys.argv[1:]
    set_app_id()
    env = environment()
    splash = Splash(enabled=not has_console())

    if needs_sync():
        try:
            uv = find_uv()
        except Exception as error:
            splash.close()
            show_error("Could not prepare uv", f"{error}\n\nDetails: {LAUNCHER_LOG}")
            return 1
        sync = [str(uv), "sync", "--project", str(ROOT)]
        if (ROOT / "uv.lock").is_file():
            sync.append("--locked")
        process = start(sync, env, LAUNCHER_LOG)
        splash.wait("Preparing the environment - only on the first start or after an update…",
                    lambda: process.poll() is not None, detail=lambda: last_activity(LAUNCHER_LOG))
        if process.returncode != 0:
            splash.close()
            show_error("Could not prepare the environment", tail(LAUNCHER_LOG))
            return process.returncode
        STAMP.write_text(deps_hash())

    READY_FLAG.unlink(missing_ok=True)
    python = venv_python()
    if has_console() and WINDOWS:
        python = python.with_name("python.exe")
    app = start([str(python), str(ROOT / "main.py"), *args], env, APP_LOG)
    deadline = time.monotonic() + 120
    splash.wait("Starting the application…",
                lambda: READY_FLAG.exists() or app.poll() is not None or time.monotonic() > deadline)
    splash.close()

    code = app.wait()
    if code not in (0, 130):
        show_error(f"{APP} exited with an error (code {code})", tail(APP_LOG) or tail(LAUNCHER_LOG))
    return code


if __name__ == "__main__":
    sys.exit(main())
