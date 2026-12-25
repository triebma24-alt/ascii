"""Eigenes Konsolenfenster unter Windows: öffnen, Schrift und Größe einstellen."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path

Rect = tuple[int, int, int, int]

COLUMNS = 200
FONT_HEIGHTS = (20, 18, 16, 14, 12, 10, 8, 6)
TITLE = "Claude-Auge"


def open_window(args: list[str]) -> int:
    """Startet die Animation in einem neuen, eigenständigen Fenster."""
    if os.name != "nt":
        print("--window gibt es nur unter Windows. Bitte ohne --window starten.", file=sys.stderr)
        return 2
    main = Path(__file__).with_name("main.py")
    conhost = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "conhost.exe"
    # conhost direkt starten: Nur dort lassen sich Schrift und Größe selbst wählen.
    subprocess.Popen(
        [str(conhost), sys.executable, str(main), "--in-window", *args],
        cwd=str(Path.home()), close_fds=True,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    return 0


if os.name == "nt":
    from ctypes import wintypes

    class _FontInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.ULONG), ("nFont", wintypes.DWORD),
            ("dwFontSize", wintypes._COORD), ("FontFamily", wintypes.UINT),
            ("FontWeight", wintypes.UINT), ("FaceName", wintypes.WCHAR * 32),
        ]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _u32 = ctypes.WinDLL("user32")
    _k32.CreateFileW.restype = wintypes.HANDLE
    _k32.CreateFileW.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    for _name in ("GetCurrentConsoleFontEx", "SetCurrentConsoleFontEx"):
        getattr(_k32, _name).argtypes = (
            wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(_FontInfo)
        )
    _k32.GetLargestConsoleWindowSize.restype = wintypes._COORD
    _k32.GetLargestConsoleWindowSize.argtypes = (wintypes.HANDLE,)
    _k32.SetConsoleScreenBufferSize.argtypes = (wintypes.HANDLE, wintypes._COORD)
    _k32.SetConsoleWindowInfo.argtypes = (
        wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(wintypes.SMALL_RECT)
    )
    _k32.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    _k32.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _k32.GetConsoleWindow.restype = wintypes.HWND
    _u32.SetForegroundWindow.argtypes = (wintypes.HWND,)

    def _open(name: str) -> int:
        # Lesen + Schreiben, gemeinsam genutzt, vorhandenes Gerät.
        return _k32.CreateFileW(name, 0xC0000000, 3, None, 3, 0, None)


def gaze_toward(cursor: tuple[int, int], eye: Rect) -> tuple[float, float]:
    """Blickrichtung (-1..1) vom Auge im Rechteck `eye` zum Mauszeiger.

    Nah am Auge folgt der Blick fein, weit entfernt läuft er sanft gegen den Rand.
    """
    left, top, right, bottom = eye
    reach = max(1.0, (right - left) * 0.26)
    x = (cursor[0] - (left + right) / 2) / reach
    y = (cursor[1] - (top + bottom) / 2) / reach
    norm = (1 + x * x + y * y) ** 0.5
    return x / norm, y / norm


def cursor_gaze() -> tuple[float, float] | None:
    """Blickrichtung zum Mauszeiger auf dem ganzen Bildschirm (nur Windows)."""
    if os.name != "nt":
        return None
    point, rect = wintypes.POINT(), wintypes.RECT()
    if not _u32.GetCursorPos(ctypes.byref(point)):
        return None  # z. B. bei gesperrtem Bildschirm
    hwnd = wintypes.HWND(_k32.GetConsoleWindow())
    if not (_u32.IsWindowVisible(hwnd) and _u32.GetWindowRect(hwnd, ctypes.byref(rect))
            and rect.right > rect.left):
        # Terminal ohne eigenes Konsolenfenster: Bildschirmmitte als Bezugspunkt.
        rect = wintypes.RECT(0, 0, _u32.GetSystemMetrics(0), _u32.GetSystemMetrics(1))
    return gaze_toward((point.x, point.y), (rect.left, rect.top, rect.right, rect.bottom))


def font_aspect() -> float | None:
    """Verhältnis Höhe zu Breite einer Zelle, falls die Konsole es verrät."""
    if os.name != "nt" or os.environ.get("WT_SESSION") or os.environ.get("TERM_PROGRAM"):
        return None  # dort meldet Windows nur Platzhalterwerte
    handle = _open("CONOUT$")
    info = _FontInfo(cbSize=ctypes.sizeof(_FontInfo))
    ok = _k32.GetCurrentConsoleFontEx(handle, False, ctypes.byref(info))
    _k32.CloseHandle(handle)
    if not ok or not info.dwFontSize.X:
        return None
    return min(3.0, max(1.2, info.dwFontSize.Y / info.dwFontSize.X))


def prepare_window(view_ratio: float) -> None:
    """Wählt die größte Schrift, mit der das hochaufgelöste Auge auf den Schirm passt.

    `view_ratio` ist Höhe zu Breite des Bildausschnitts.
    """
    _k32.SetConsoleTitleW(TITLE)
    out, inp = _open("CONOUT$"), _open("CONIN$")
    try:
        columns, rows = COLUMNS, 0
        for height in FONT_HEIGHTS:
            info = _FontInfo(cbSize=ctypes.sizeof(_FontInfo))
            info.dwFontSize = wintypes._COORD(0, height)
            info.FontFamily, info.FontWeight, info.FaceName = 54, 400, "Consolas"
            _k32.SetCurrentConsoleFontEx(out, False, ctypes.byref(info))
            _k32.GetCurrentConsoleFontEx(out, False, ctypes.byref(info))
            aspect = info.dwFontSize.Y / max(1, info.dwFontSize.X)
            rows = round(columns / aspect * view_ratio) + 1
            largest = _k32.GetLargestConsoleWindowSize(out)
            if largest.X >= columns + 1 and largest.Y >= rows + 1:
                break
        else:
            columns, rows = min(columns, largest.X), min(rows, largest.Y)
        # Erst verkleinern, dann Puffer setzen, dann Fenster auf Puffergröße ziehen.
        tiny = wintypes.SMALL_RECT(0, 0, 1, 1)
        _k32.SetConsoleWindowInfo(out, True, ctypes.byref(tiny))
        _k32.SetConsoleScreenBufferSize(out, wintypes._COORD(columns, rows))
        full = wintypes.SMALL_RECT(0, 0, columns - 1, rows - 1)
        _k32.SetConsoleWindowInfo(out, True, ctypes.byref(full))

        # QuickEdit aus: sonst hält ein Mausklick ins Fenster die Animation an.
        mode = wintypes.DWORD()
        if _k32.GetConsoleMode(inp, ctypes.byref(mode)):
            _k32.SetConsoleMode(inp, (mode.value & ~0x0040) | 0x0080)
        _center(_k32.GetConsoleWindow())
    finally:
        _k32.CloseHandle(out)
        _k32.CloseHandle(inp)


def _center(hwnd: int) -> None:
    work, rect = wintypes.RECT(), wintypes.RECT()
    _u32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)
    _u32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    x = work.left + max(0, (work.right - work.left - (rect.right - rect.left)) // 2)
    y = work.top + max(0, (work.bottom - work.top - (rect.bottom - rect.top)) // 2)
    _u32.SetWindowPos(wintypes.HWND(hwnd), None, x, y, 0, 0, 0x0001 | 0x0004)
    _u32.SetForegroundWindow(hwnd)
