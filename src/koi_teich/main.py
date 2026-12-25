"""ASCII-Teich von oben mit Kois, Goldfischen, einem Wels und Elritzen."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

if __package__ in (None, ""):  # Direktstart: python src/koi_teich/main.py
    sys.path[0] = str(Path(__file__).resolve().parents[1])

from eye_anim.main import _fps, _size, enable_windows_ansi, run

try:
    import numpy  # noqa: F401
except ImportError:
    print("Es fehlt numpy: python -m pip install -r requirements.txt", file=sys.stderr)
    raise SystemExit(3) from None

from eye_claude.renderer import CellFrame
from eye_claude.window import font_aspect
from koi_teich.pond import MAX_KOI, MIN_KOI, Pond
from koi_teich.renderer import CHARSETS, LIGHTS, MIN_HEIGHT, MIN_WIDTH, PondRasterizer
from koi_teich.window import SmoothTerminal, mouse, open_window, prepare_window

MAX_WIDTH, MAX_HEIGHT = 220, 74  # begrenzt die Rechenzeit in riesigen Fenstern
WARM_UP = 6.0  # Sekunden Vorlauf, damit sich die Fische schon verteilt haben


class PondApp:
    """Verbindet Tastatur und Maus mit dem Teich und baut das Gesamtbild."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.pond = Pond(koi=args.koi, seed=args.seed)
        self.pond.rain = args.rain
        for _ in range(int(WARM_UP * 20)):
            self.pond.update(1 / 20)
        self.charset, self.light = args.charset, args.light
        self.fixed_size = args.size
        self.aspect = font_aspect() or 2.0
        self.follow = not args.no_mouse
        self.mouse = mouse
        self.paused, self.running = False, True
        self._pressed = False
        self._raster: PondRasterizer | None = None
        self._area = (0, 0, 1, 1, 1, 1)  # Lage des Bildes im Fenster, für die Maus

    def handle(self, key: str) -> None:
        pond = self.pond
        if key in ("q", "esc"):
            self.running = False
        elif key == "f":
            pond.feed()
        elif key == " ":
            pond.scare(*(pond.lure or (0.0, 0.0)))
        elif key == "r":
            pond.rain = not pond.rain
        elif key in ("+", "="):
            pond.add_koi()
        elif key in ("-", "_"):
            pond.remove_koi()
        elif key == "t":
            names = list(LIGHTS)
            self.light = names[(names.index(self.light) + 1) % len(names)]
            if self._raster is not None:
                self._raster.set_light(self.light)
        elif key == "b":
            self.charset = CHARSETS[(CHARSETS.index(self.charset) + 1) % len(CHARSETS)]
            self._raster = None
        elif key == "m":
            self.follow = not self.follow
        elif key == "p":
            self.paused = not self.paused

    def _use_mouse(self) -> None:
        state = self.mouse() if self.follow and self._raster is not None else None
        if state is None:
            self.pond.lure, self._pressed = None, False
            return
        left, top, width, height, columns, rows = self._area
        x = ((state[0] * columns - left) / width * 2 - 1) * self.pond.shape.ratio
        y = (state[1] * rows - top) / height * 2 - 1
        in_water = self.pond.shape.level(x, y) < 0.95
        self.pond.lure = (x, y) if in_water else None
        if state[2] and not self._pressed and in_water:
            self.pond.feed(x, y)
        self._pressed = state[2]

    def _status(self) -> str:
        state = "Pause" if self.paused else self.light
        return (
            f"[{state} | {self.pond.koi_count} Kois]  Klick/f Futter  Leer erschrecken  +/- Kois  "
            f"r Regen {'an' if self.pond.rain else 'aus'}  t Tageszeit  "
            f"m Maus {'an' if self.follow else 'aus'}  b Zeichen  p Pause  q Ende"
        )

    def frame(self, dt: float) -> CellFrame:
        width, height = self.fixed_size or shutil.get_terminal_size((160, 50))
        full = CellFrame.blank(max(1, width), max(1, height))
        pond_w, pond_h = min(width, MAX_WIDTH), min(height - 1, MAX_HEIGHT)
        if pond_w < MIN_WIDTH or pond_h < MIN_HEIGHT:
            full.text(0, 0, f"Fenster zu klein (min. {MIN_WIDTH}x{MIN_HEIGHT + 1})")
            return full
        raster = self._raster
        if raster is None or (raster.width, raster.height) != (pond_w, pond_h):
            raster = self._raster = PondRasterizer(
                pond_w, pond_h, self.charset, self.light, self.aspect
            )
            self.pond.resize(raster.ratio)
        x, y = (width - pond_w) // 2, (height - 1 - pond_h) // 2
        self._area = (x, y, pond_w, pond_h, width, height)
        if not self.paused:
            self._use_mouse()
            self.pond.update(dt)
        cells = raster.render(self.pond)
        area = slice(y, y + pond_h), slice(x, x + pond_w)
        full.chars[area], full.fg[area], full.bg[area] = cells.chars, cells.fg, cells.bg
        full.text(1, height - 1, self._status()[: width - 2])
        return full


def _koi(text: str) -> int:
    value = int(text)
    if not MIN_KOI <= value <= MAX_KOI:
        raise argparse.ArgumentTypeError(f"zwischen {MIN_KOI} und {MAX_KOI}")
    return value


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="koi_teich", description=__doc__)
    parser.add_argument("--window", action="store_true", help="eigenes Fenster öffnen (Windows)")
    parser.add_argument("--in-window", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--light", choices=list(LIGHTS), default="abend", help="Tageszeit")
    parser.add_argument("--koi", type=_koi, default=7, help=f"Zahl der Kois, {MIN_KOI} bis {MAX_KOI}")
    parser.add_argument("--rain", action="store_true", help="mit Regen starten")
    parser.add_argument("--charset", choices=CHARSETS, default="ascii", help="Zeichenvorrat")
    parser.add_argument("--fps", type=_fps, default=25.0, help="Bildrate (Standard: 25)")
    parser.add_argument("--size", type=_size, help="feste Größe, z. B. 200x63")
    parser.add_argument("--duration", type=float, help="nach so vielen Sekunden beenden")
    parser.add_argument("--seed", type=int, help="Zufallsstart für wiederholbare Abläufe")
    parser.add_argument("--no-mouse", action="store_true", help="Mauszeiger nicht beachten")
    parser.add_argument("--no-color", action="store_true", help="ohne Farbe (auch: NO_COLOR)")
    parser.add_argument("--snapshot", action="store_true", help="ein Einzelbild als Text ausgeben")
    return parser.parse_args(argv)


def _animate(args: argparse.Namespace) -> int:
    if args.in_window:
        prepare_window()
    app = PondApp(args)
    if args.snapshot:
        print("\n".join(line.rstrip() for line in app.frame(1 / 25).lines()[:-1]))
        return 0
    if not sys.stdout.isatty() and args.duration is None:
        print("Kein Terminal erkannt. Nutze --window, --snapshot oder --duration.", file=sys.stderr)
        return 2
    enable_windows_ansi()
    color = not args.no_color and not os.environ.get("NO_COLOR")
    run(app, SmoothTerminal(sys.stdout, color), args.fps, args.duration)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    args = parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.window:
        return open_window([arg for arg in argv if arg != "--window"])
    try:
        return _animate(args)
    except Exception:
        if not args.in_window:
            raise
        # Sonst schlösse sich das Fenster, bevor man den Fehler lesen kann.
        import traceback

        traceback.print_exc()
        input("\nEnter schließt das Fenster.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
