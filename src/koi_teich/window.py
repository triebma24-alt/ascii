"""Eigenes Fenster für den Teich und Mausposition darin (nur Windows).

Schrift und Größe stellt die vorhandene Funktion des Claude-Auges ein.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import TextIO

from eye_claude import window as console
from eye_claude.renderer import CellFrame, CellTerminal

TITLE = "Koi-Teich"
VIEW_RATIO = 0.62  # Höhe zu Breite des Bildes


class SmoothTerminal(CellTerminal):
    """Schreibt im Hintergrund, während schon das nächste Bild berechnet wird.

    Die Windows-Konsole hält das Programm beim Malen auf; so geht diese Zeit nicht verloren.
    """

    def __init__(self, stream: TextIO, color: bool = True) -> None:
        super().__init__(stream, color)
        self._pool = ThreadPoolExecutor(1)
        self._job: Future | None = None

    def _write(self, data: str) -> None:
        self.stream.write(data)
        self.stream.flush()

    def _finish(self) -> None:
        job, self._job = self._job, None
        if job is not None:
            job.result()

    def present(self, frame: CellFrame) -> int:
        data = self.diff(frame)
        self.front = frame
        self._finish()  # höchstens ein Bild Vorsprung
        if data:
            self._job = self._pool.submit(self._write, self.SYNC_ON + data + self.SYNC_OFF)
        return len(data)

    def leave(self) -> None:
        try:
            self._finish()
        finally:
            self._pool.shutdown()
            super().leave()


def open_window(args: list[str]) -> int:
    """Startet den Teich in einem neuen, eigenständigen Fenster."""
    if os.name != "nt":
        print("--window gibt es nur unter Windows. Bitte ohne --window starten.", file=sys.stderr)
        return 2
    main = Path(__file__).with_name("main.py")
    conhost = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "conhost.exe"
    subprocess.Popen(
        [str(conhost), sys.executable, str(main), "--in-window", *args],
        cwd=str(Path.home()), close_fds=True,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    return 0


def prepare_window() -> None:
    console.prepare_window(VIEW_RATIO)
    ctypes.WinDLL("kernel32").SetConsoleTitleW(TITLE)


def mouse() -> tuple[float, float, bool] | None:
    """Mausposition im Fenster (je 0..1) und ob links geklickt ist.

    None, wenn der Zeiger außerhalb liegt oder ein anderes Programm im Vordergrund ist.
    """
    if os.name != "nt":
        return None
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetConsoleWindow.restype = user32.GetForegroundWindow.restype = wintypes.HWND
    handle = kernel32.GetConsoleWindow()
    if not handle or user32.GetForegroundWindow() != handle:
        return None
    hwnd, point, area = wintypes.HWND(handle), wintypes.POINT(), wintypes.RECT()
    if not (user32.GetCursorPos(ctypes.byref(point))
            and user32.ScreenToClient(hwnd, ctypes.byref(point))
            and user32.GetClientRect(hwnd, ctypes.byref(area)) and area.right and area.bottom):
        return None
    x, y = point.x / area.right, point.y / area.bottom
    if not (0 <= x < 1 and 0 <= y < 1):
        return None
    user32.GetAsyncKeyState.restype = ctypes.c_short
    return x, y, user32.GetAsyncKeyState(1) < 0
