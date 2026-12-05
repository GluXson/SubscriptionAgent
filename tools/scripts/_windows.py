"""Funkcje Windows dla odczytu historii (ctypes, bez dodatkowych bibliotek).

- open_shared(path): otwarcie pliku do odczytu z pelnym wspoldzieleniem (FILE_SHARE_READ|WRITE|DELETE).
  Dziala, gdy przegladarka ma plik otwarty do zapisu - w przeciwienstwie do shutil.copy2 (CopyFile2).
- locking_processes(path): ktore procesy trzymaja plik (Restart Manager - to samo API, ktorego uzywa
  instalator Windows, zeby napisac "zamknij te programy"). Dzieki temu wiemy DOKLADNIE, co zamknac.

Na innych systemach: open_shared = zwykle open(), locking_processes = [].
"""

from __future__ import annotations

import os
import sys

IS_WINDOWS = sys.platform == "win32"

GENERIC_READ = 0x80000000
SHARE_ALL = 0x00000007
OPEN_EXISTING = 3
FLAG_SEQUENTIAL_SCAN = 0x08000000
ERROR_SHARING_VIOLATION = 32
ERROR_LOCK_VIOLATION = 33
ERROR_MORE_DATA = 234


def _kernel32():
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    return k32


def open_shared(path: str | os.PathLike):
    """Plik do odczytu binarnego, ktory nie blokuje innych procesow i nie jest przez nie blokowany."""
    if not IS_WINDOWS:
        return open(path, "rb")
    import ctypes
    import msvcrt

    k32 = _kernel32()
    handle = k32.CreateFileW(str(path), GENERIC_READ, SHARE_ALL, None, OPEN_EXISTING, FLAG_SEQUENTIAL_SCAN, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        code = ctypes.get_last_error()
        raise OSError(code, ctypes.FormatError(code).strip(), str(path), code)
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError:
        k32.CloseHandle(handle)
        raise
    return os.fdopen(fd, "rb")


def locking_processes(path: str | os.PathLike) -> list[tuple[int, str]]:
    """(pid, nazwa programu) procesow, ktore maja plik otwarty. Pusta lista, gdy nie da sie sprawdzic."""
    if not IS_WINDOWS:
        return []
    try:
        import ctypes
        from ctypes import wintypes

        class FILETIME(ctypes.Structure):
            _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

        class RM_UNIQUE_PROCESS(ctypes.Structure):
            _fields_ = [("dwProcessId", wintypes.DWORD), ("ProcessStartTime", FILETIME)]

        class RM_PROCESS_INFO(ctypes.Structure):
            _fields_ = [("Process", RM_UNIQUE_PROCESS), ("strAppName", wintypes.WCHAR * 256),
                        ("strServiceShortName", wintypes.WCHAR * 64), ("ApplicationType", wintypes.DWORD),
                        ("AppStatus", wintypes.ULONG), ("TSSessionId", wintypes.DWORD),
                        ("bRestartable", wintypes.BOOL)]

        rm = ctypes.WinDLL("rstrtmgr")
        session = wintypes.DWORD()
        key = ctypes.create_unicode_buffer(64)
        if rm.RmStartSession(ctypes.byref(session), 0, key) != 0:
            return []
        try:
            files = (wintypes.LPCWSTR * 1)(str(path))
            if rm.RmRegisterResources(session, 1, files, 0, None, 0, None) != 0:
                return []
            needed, count, reasons = wintypes.UINT(0), wintypes.UINT(0), wintypes.DWORD(0)
            result = rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), None, ctypes.byref(reasons))
            if result == 0 or needed.value == 0:
                return []
            if result != ERROR_MORE_DATA:
                return []
            infos = (RM_PROCESS_INFO * needed.value)()
            count = wintypes.UINT(needed.value)
            if rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), infos, ctypes.byref(reasons)) != 0:
                return []
            found = []
            for info in infos[: count.value]:
                pid = int(info.Process.dwProcessId)
                found.append((pid, process_name(pid) or info.strAppName))
            return found
        finally:
            rm.RmEndSession(session)
    except Exception:
        return []


def process_name(pid: int) -> str:
    try:
        import psutil

        return psutil.Process(pid).name()
    except Exception:
        return ""
