"""Ikona okna i paska zadan na Windows.

Okno natywne (pywebview) dziala w osobnym procesie, ktory NiceGUI uruchamia metoda "spawn" - ten
proces wykonuje main.py jako modul `__mp_main__`. Tam (w tym samym procesie co okno):
1. ustawiamy AppUserModelID - wspolny z launcherem, wiec okienko startowe i aplikacja maja jeden
   przycisk na pasku zadan z ikona swinki (a nie ikone Pythona albo pusta),
2. po pokazaniu okna nadajemy mu ikony w dokladnych rozmiarach: mala (pasek tytulu) i duza (pasek zadan,
   Alt+Tab). NiceGUI wczytuje ikone bez podania rozmiaru, co daje rozmyta albo pusta ikone.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

APP_ID = "nicegui.SubscriptionAgent"
ICON = Path(__file__).resolve().parent / "static" / "favicon.ico"
WM_SETICON, ICON_SMALL, ICON_BIG = 0x0080, 0, 1
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
GCLP_HICON, GCLP_HICONSM = -14, -34
SM_CXICON, SM_CXSMICON = 11, 49


def set_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def _process_windows() -> list[int]:
    """Widoczne okna glowne nalezace do tego procesu."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[int] = []
    pid = os.getpid()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0 \
                and not user32.GetWindow(hwnd, 4):
            found.append(hwnd)
        return True

    user32.EnumWindows(callback, 0)
    return found


def apply_icon(hwnd: int, icon: Path = ICON) -> bool:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                  wintypes.UINT]
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = wintypes.LPARAM
    small_size = max(16, user32.GetSystemMetrics(SM_CXSMICON))
    big_size = max(48, user32.GetSystemMetrics(SM_CXICON))
    small = user32.LoadImageW(None, str(icon), IMAGE_ICON, small_size, small_size, LR_LOADFROMFILE)
    big = user32.LoadImageW(None, str(icon), IMAGE_ICON, big_size, big_size, LR_LOADFROMFILE)
    if not small or not big:
        return False
    user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, small)
    user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, big)
    try:
        setter = user32.SetClassLongPtrW
        setter.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        setter(hwnd, GCLP_HICON, big)
        setter(hwnd, GCLP_HICONSM, small)
    except Exception:
        pass
    return True


def fix_window_icon_in_this_process(timeout_s: float = 60.0) -> None:
    """Dla procesu okna: AppUserModelID od razu, ikony po pojawieniu sie okna (kilka razy, bo NiceGUI
    ustawia wlasna ikone w zdarzeniu 'shown' - nasza ma byc ostatnia)."""
    if sys.platform != "win32" or not ICON.is_file():
        return
    set_app_id()

    def work() -> None:
        deadline = time.monotonic() + timeout_s
        applied = 0
        while time.monotonic() < deadline and applied < 4:
            try:
                windows = _process_windows()
                if windows:
                    for hwnd in windows:
                        apply_icon(hwnd)
                    applied += 1
                    time.sleep(1.0 * applied)
                    continue
            except Exception:
                return
            time.sleep(0.2)

    threading.Thread(target=work, name="window-icon", daemon=True).start()
