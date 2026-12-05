"""Budowanie launchera dla biezacego systemu (Windows -> .exe, Linux -> binarka).

Te same komendy w bashu, cmd i PowerShellu (uv nie jest potrzebny):

    python -m pip install pyinstaller
    python launcher/build.py

PyInstaller nie kompiluje krzyzowo: plik .exe trzeba zbudowac na Windowsie.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "cache" / "build"
NAME = "SubscriptionAgent"


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("Brak PyInstaller. Uruchom: python -m pip install pyinstaller", file=sys.stderr)
        return 1

    windows = platform.system() == "Windows"
    args = [
        sys.executable, "-m", "PyInstaller",
        "--onefile", "--clean", "--noconfirm",
        "--name", NAME,
        "--distpath", str(ROOT),
        "--workpath", str(BUILD),
        "--specpath", str(BUILD),
    ]
    icon = ROOT / "launcher" / "icon.ico"
    if windows:
        args.append("--noconsole")
        if icon.is_file():
            args += ["--icon", str(icon)]
    args.append(str(ROOT / "launcher" / "launcher.py"))

    subprocess.run(args, check=True)
    shutil.rmtree(BUILD, ignore_errors=True)

    output = ROOT / (f"{NAME}.exe" if windows else NAME)
    print(f"\nGotowe: {output} ({output.stat().st_size / 1_000_000:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
