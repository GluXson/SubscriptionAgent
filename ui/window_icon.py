"""Window and taskbar icon on Windows.

The native window (pywebview) runs in a separate process that NiceGUI starts with the "spawn" method - that
process executes main.py as the `__mp_main__` module. There (in the same process as the window):
1. we set the AppUserModelID - shared with the launcher, so the start window and the app have one
   taskbar button with the piggy-bank icon (not the Python icon or an empty one),
2. after the window shows we give it icons in exact sizes: small (title bar) and large (taskbar,
   Alt+Tab). NiceGUI loads the icon without a size, which gives a blurry or empty icon.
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
    """Visible top-level windows belonging to this process."""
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
    """For the window process: AppUserModelID right away, icons after the window appears (several times, because NiceGUI
    sets its own icon in the 'shown' event - ours must be the last)."""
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
