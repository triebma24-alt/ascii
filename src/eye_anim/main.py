"""Startpunkt: Argumente, Tastatur, FPS-Limiter und Hauptschleife."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

if __package__ in (None, ""):  # Direktstart: python src/eye_anim/main.py
    sys.path[0] = str(Path(__file__).resolve().parents[1])

from eye_anim.layers import IRIS_COLORS, RAMPS, build_eye
from eye_anim.renderer import MIN_HEIGHT, MIN_WIDTH, EyeRasterizer, Frame, TerminalRenderer
from eye_anim.states import MOODS, Animator, Pose

STATUS_COLOR = 0x909090
MAX_WIDTH, MAX_HEIGHT = 130, 45  # begrenzt die Rechenzeit in riesigen Fenstern


class FrameLimiter:
    """Hält feste Bildtermine ein; holt nach einer Verzögerung nichts nach."""

    def __init__(self, fps: float) -> None:
        self.interval = 1.0 / fps
        self.deadline = time.perf_counter() + self.interval

    def wait(self) -> None:
        now = time.perf_counter()
        if now < self.deadline:
            time.sleep(self.deadline - now)
            self.deadline += self.interval
        else:
            self.deadline = now + self.interval


class Keyboard:
    """Nicht blockierende Tastatur für Windows und POSIX."""

    ARROWS_WIN = {"H": "up", "P": "down", "K": "left", "M": "right"}
    ARROWS_ANSI = {"A": "up", "B": "down", "D": "left", "C": "right"}

    def __init__(self) -> None:
        self.active = sys.stdin is not None and sys.stdin.isatty()
        self._saved = None

    def __enter__(self) -> "Keyboard":
        if self.active and os.name != "nt":
            import termios
            import tty

            self._saved = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin.fileno())
        return self

    def __exit__(self, *_: object) -> None:
        if self._saved is not None:
            import termios

            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self._saved)

    def read(self) -> list[str]:
        if not self.active:
            return []
        return self._read_windows() if os.name == "nt" else self._read_posix()

    def _read_windows(self) -> list[str]:
        import msvcrt

        keys = []
        while msvcrt.kbhit():
            char = msvcrt.getwch()
            if char in "\x00\xe0":
                keys.append(self.ARROWS_WIN.get(msvcrt.getwch(), ""))
            else:
                keys.append("esc" if char == "\x1b" else char.lower())
        return keys

    def _read_posix(self) -> list[str]:
        import select

        data = ""
        while select.select([sys.stdin], [], [], 0)[0]:
            chunk = os.read(sys.stdin.fileno(), 64).decode("utf-8", "ignore")
            if not chunk:
                break
            data += chunk
        keys, i = [], 0
        while i < len(data):
            if data[i] == "\x1b" and data[i + 1:i + 2] in ("[", "O"):
                keys.append(self.ARROWS_ANSI.get(data[i + 2:i + 3], ""))
                i += 3
            else:
                keys.append("esc" if data[i] == "\x1b" else data[i].lower())
                i += 1
        return keys


def enable_windows_ansi() -> None:
    """Schaltet ANSI-Escape-Codes in der klassischen Windows-Konsole ein."""
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetStdHandle.restype = wintypes.HANDLE
    kernel32.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    handle = kernel32.GetStdHandle(wintypes.DWORD(-11 & 0xFFFFFFFF))
    mode = wintypes.DWORD()
    if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        kernel32.SetConsoleMode(handle, mode.value | 0x0004)


class App:
    LOOK = {
        "left": (-0.5, 0), "right": (0.5, 0), "up": (0, -0.5), "down": (0, 0.5),
        "a": (-0.5, 0), "d": (0.5, 0), "w": (0, -0.5), "s": (0, 0.5),
    }

    def __init__(self, args: argparse.Namespace) -> None:
        self.rig = build_eye()
        self.animator = Animator(args.mood, args.seed)
        self.charset = args.charset
        self.iris = args.iris
        self.fixed_size = args.size
        self.paused = False
        self.running = True
        self.pose = Pose()
        self._raster: EyeRasterizer | None = None

    def handle(self, key: str) -> None:
        eye = self.animator
        if key in ("q", "esc"):
            self.running = False
        elif key in self.LOOK:
            eye.look(*self.LOOK[key])
        elif key.isdigit() and 1 <= int(key) <= len(MOODS):
            eye.set_mood(list(MOODS)[int(key) - 1])
        elif key == "m":
            eye.next_mood()
        elif key == " ":
            eye.blink()
        elif key == "h":
            eye.blink(0.55)
        elif key == "0":
            eye.center()
        elif key in ("+", "="):
            eye.change_light(0.25)
        elif key in ("-", "_"):
            eye.change_light(-0.25)
        elif key == "c":
            names = list(IRIS_COLORS)
            self.iris = names[(names.index(self.iris) + 1) % len(names)]
            self._raster = None
        elif key == "b":
            names = list(RAMPS)
            self.charset = names[(names.index(self.charset) + 1) % len(names)]
            self._raster = None
        elif key == "p":
            self.paused = not self.paused

    def frame(self, dt: float) -> Frame:
        if not self.paused:
            self.pose = self.animator.update(dt)
        width, height = self.fixed_size or shutil.get_terminal_size((100, 30))
        eye_w, eye_h = min(width, MAX_WIDTH), min(height - 1, MAX_HEIGHT)
        if eye_w < MIN_WIDTH or eye_h < MIN_HEIGHT:
            small = Frame(max(1, width), max(1, height))
            small.text(0, 0, f"Fenster zu klein (min. {MIN_WIDTH}x{MIN_HEIGHT + 1})")
            return small
        raster = self._raster
        if raster is None or (raster.width, raster.height) != (eye_w, eye_h):
            raster = EyeRasterizer(self.rig, eye_w, eye_h, self.charset, self.iris)
            self._raster = raster
        eye = raster.render(self.pose)
        if (eye_w, eye_h + 1) == (width, height):
            # Gleiche Breite: nur die Statuszeile anhängen.
            eye.height = height
            eye.chars += [" "] * width
            eye.colors += [-1] * width
            full = eye
        else:
            full = Frame(width, height)
            x0, y0 = (width - eye_w) // 2, (height - 1 - eye_h) // 2
            for y in range(eye_h):
                a = (y0 + y) * width + x0
                full.chars[a:a + eye_w] = eye.chars[y * eye_w:(y + 1) * eye_w]
                full.colors[a:a + eye_w] = eye.colors[y * eye_w:(y + 1) * eye_w]
        full.text(1, height - 1, self._status()[: width - 2], STATUS_COLOR)
        return full

    def _status(self) -> str:
        state = "Pause" if self.paused else self.animator.mood.name
        return (
            f"[{state}]  1-4 Stimmung  Pfeile Blick  Leer Blinzeln  "
            f"+/- Licht {self.animator.light:.0%}  c Iris  b Zeichen  p Pause  q Ende"
        )


def _size(text: str) -> tuple[int, int]:
    try:
        width, height = (int(part) for part in text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError("Format: BREITExHÖHE, z. B. 100x30") from None
    if width < MIN_WIDTH or height < MIN_HEIGHT + 1:
        raise argparse.ArgumentTypeError(f"mindestens {MIN_WIDTH}x{MIN_HEIGHT + 1}")
    return width, height


def _fps(text: str) -> float:
    value = float(text)
    if not 1 <= value <= 120:
        raise argparse.ArgumentTypeError("FPS muss zwischen 1 und 120 liegen")
    return value


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="eye_anim", description=__doc__)
    parser.add_argument("--mood", choices=list(MOODS), default="ruhig", help="Startstimmung")
    parser.add_argument("--iris", choices=list(IRIS_COLORS), default="blau", help="Irisfarbe")
    parser.add_argument("--charset", choices=list(RAMPS), default="ascii", help="Schattierung")
    parser.add_argument("--fps", type=_fps, default=30.0, help="Bildrate (Standard: 30)")
    parser.add_argument("--size", type=_size, help="feste Größe, z. B. 100x30")
    parser.add_argument("--duration", type=float, help="nach so vielen Sekunden beenden")
    parser.add_argument("--seed", type=int, help="Zufallsstart für wiederholbare Abläufe")
    parser.add_argument("--no-color", action="store_true", help="ohne Farbe (auch: NO_COLOR)")
    parser.add_argument("--snapshot", action="store_true", help="ein Einzelbild als Text ausgeben")
    return parser.parse_args(argv)


def run(app: App, terminal: TerminalRenderer, fps: float, duration: float | None) -> int:
    limiter = FrameLimiter(fps)
    start = last = time.perf_counter()
    frames = 0
    terminal.enter()
    try:
        with Keyboard() as keyboard:
            while app.running:
                for key in keyboard.read():
                    app.handle(key)
                now = time.perf_counter()
                if duration is not None and now - start >= duration:
                    break
                # Nach Aussetzern (z. B. Standby) nicht in die Zukunft springen.
                terminal.present(app.frame(min(now - last, 0.1)))
                last = now
                frames += 1
                limiter.wait()
    except KeyboardInterrupt:
        pass
    finally:
        terminal.leave()
    return frames


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    app = App(args)
    if args.snapshot:
        frame = app.frame(1 / 30)
        print("\n".join(line.rstrip() for line in frame.lines()[:-1]))
        return 0
    if not sys.stdout.isatty() and args.duration is None:
        print("Kein Terminal erkannt. Nutze --snapshot oder --duration.", file=sys.stderr)
        return 2
    enable_windows_ansi()
    color = not args.no_color and not os.environ.get("NO_COLOR")
    run(app, TerminalRenderer(sys.stdout, color), args.fps, args.duration)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
