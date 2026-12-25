"""Hochaufgelöstes ASCII-Auge mit dem Claude-Stern als Pupille."""

from __future__ import annotations

import argparse
import math
import os
import shutil
import sys
from pathlib import Path

if __package__ in (None, ""):  # Direktstart: python src/eye_claude/main.py
    sys.path[0] = str(Path(__file__).resolve().parents[1])

from eye_anim.main import App, _fps, _size, enable_windows_ansi, run
from eye_anim.states import MANUAL_HOLD, MOODS, Animator, Pose

try:
    import numpy  # noqa: F401
except ImportError:
    print("Es fehlt numpy: python -m pip install -r requirements.txt", file=sys.stderr)
    raise SystemExit(3) from None

from eye_claude.layers import IRIS_COLORS, VIEW, build_detail_eye
from eye_claude.motifs import MOTIFS
from eye_claude.renderer import (
    CHARSETS, IRISES, MIN_HEIGHT, MIN_WIDTH, CellFrame, CellTerminal, DetailRasterizer,
)
from eye_claude.window import cursor_gaze, font_aspect, open_window, prepare_window

SPIN_SPEED = 1.1  # Drehung der Zeichen im Stern, Bogenmaß pro Sekunde
MAX_WIDTH, MAX_HEIGHT = 240, 84  # begrenzt die Rechenzeit in riesigen Fenstern
VIEW_RATIO = (VIEW[3] - VIEW[1]) / (VIEW[2] - VIEW[0])


class DetailApp(App):
    """Tastatur und Bewegung wie in der ersten Version, Bild aus dem Detail-Renderer."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.rig = build_detail_eye()
        self.animator = Animator(args.mood, args.seed)
        self.charset, self.iris = args.charset, args.iris
        self.fixed_size = args.size
        self.aspect = font_aspect() or 2.0
        self.paused, self.running = False, True
        self.pose = Pose()
        self._raster: DetailRasterizer | None = None
        self.follow = not args.no_mouse
        self.cursor = cursor_gaze
        self._manual_until = 0.0
        self.spin = 0.0
        self.motif_time = 0.0

    def handle(self, key: str) -> None:
        if key == "f":
            self.follow = not self.follow
            return
        if key in ("c", "i"):
            # c blättert durch die Farben, i durch die Motive.
            names = list(IRIS_COLORS if key == "c" else MOTIFS)
            at = names.index(self.iris) + 1 if self.iris in names else 0
            self.iris = names[at % len(names)]
            if self._raster is not None:
                self._raster.set_iris(self.iris)
            return
        super().handle(key)
        if key in self.LOOK or key == "0":
            # Pfeiltasten haben kurz Vorrang, danach folgt der Blick wieder der Maus.
            self._manual_until = self.animator.time + MANUAL_HOLD

    def _follow_cursor(self) -> None:
        if self.follow and self.animator.time >= self._manual_until:
            gaze = self.cursor()
            if gaze is not None:
                self.animator.look_at(*gaze)

    def _status(self) -> str:
        state = "Pause" if self.paused else self.animator.mood.name
        return (
            f"[{state} | {self.iris}]  1-4 Stimmung  c Farbe  i Motiv  Leer Blinzeln  "
            f"Pfeile Blick  f Maus {'an' if self.follow else 'aus'}  "
            f"+/- Licht {self.animator.light:.0%}  b Zeichen  p Pause  q Ende"
        )

    def frame(self, dt: float) -> CellFrame:
        if not self.paused:
            self._follow_cursor()
            self.pose = self.animator.update(dt)
            self.spin = (self.spin + SPIN_SPEED * dt) % math.tau
            self.motif_time += dt
        width, height = self.fixed_size or shutil.get_terminal_size((160, 55))
        eye_w, eye_h = min(width, MAX_WIDTH), min(height - 1, MAX_HEIGHT)
        full = CellFrame.blank(max(1, width), max(1, height))
        if eye_w < MIN_WIDTH or eye_h < MIN_HEIGHT:
            full.text(0, 0, f"Fenster zu klein (min. {MIN_WIDTH}x{MIN_HEIGHT + 1})")
            return full
        raster = self._raster
        if raster is None or (raster.width, raster.height) != (eye_w, eye_h):
            raster = self._raster = DetailRasterizer(
                self.rig, eye_w, eye_h, self.charset, self.iris, self.aspect
            )
        eye = raster.render(self.pose, self.spin, self.motif_time)
        x, y = (width - eye_w) // 2, (height - 1 - eye_h) // 2
        area = slice(y, y + eye_h), slice(x, x + eye_w)
        full.chars[area], full.fg[area], full.bg[area] = eye.chars, eye.fg, eye.bg
        full.text(1, height - 1, self._status()[: width - 2])
        return full


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="eye_claude", description=__doc__)
    parser.add_argument("--window", action="store_true", help="eigenes Fenster öffnen (Windows)")
    parser.add_argument("--in-window", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--mood", choices=list(MOODS), default="ruhig", help="Startstimmung")
    parser.add_argument("--iris", choices=IRISES, default="blau", help="Irisfarbe oder Motiv")
    parser.add_argument("--charset", choices=CHARSETS, default="ascii", help="Zeichenvorrat")
    parser.add_argument("--fps", type=_fps, default=30.0, help="Bildrate (Standard: 30)")
    parser.add_argument("--size", type=_size, help="feste Größe, z. B. 200x68")
    parser.add_argument("--duration", type=float, help="nach so vielen Sekunden beenden")
    parser.add_argument("--seed", type=int, help="Zufallsstart für wiederholbare Abläufe")
    parser.add_argument("--no-mouse", action="store_true", help="dem Mauszeiger nicht folgen")
    parser.add_argument("--no-color", action="store_true", help="ohne Farbe (auch: NO_COLOR)")
    parser.add_argument("--snapshot", action="store_true", help="ein Einzelbild als Text ausgeben")
    return parser.parse_args(argv)


def _animate(args: argparse.Namespace) -> int:
    if args.in_window:
        prepare_window(VIEW_RATIO)
    app = DetailApp(args)
    if args.snapshot:
        print("\n".join(line.rstrip() for line in app.frame(1 / 30).lines()[:-1]))
        return 0
    if not sys.stdout.isatty() and args.duration is None:
        print("Kein Terminal erkannt. Nutze --window, --snapshot oder --duration.", file=sys.stderr)
        return 2
    enable_windows_ansi()
    color = not args.no_color and not os.environ.get("NO_COLOR")
    run(app, CellTerminal(sys.stdout, color), args.fps, args.duration)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    args = parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.window:
        return open_window([arg for arg in argv if arg != "--window"])
    if not args.in_window:
        return _animate(args)
    try:
        return _animate(args)
    except Exception:
        # Sonst schlösse sich das Fenster, bevor man den Fehler lesen kann.
        import traceback

        traceback.print_exc()
        input("\nEnter schließt das Fenster.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
