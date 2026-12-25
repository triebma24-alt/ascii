"""Smoke-Tests für das detaillierte Auge mit Claude-Stern (benötigt numpy)."""

import io
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "src"), str(Path(__file__).parent)]

try:
    import numpy as np
except ImportError as error:
    raise unittest.SkipTest("numpy fehlt") from error

from eye_anim.states import MOODS, Pose
from eye_claude.layers import IRIS_COLORS, build_detail_eye
from eye_claude.main import DetailApp, main, parse_args
from eye_claude.renderer import CHARSETS, CellTerminal, DetailRasterizer
from eye_claude.shapes import CLAUDE_STAR, GLYPH_SHAPES
from test_smoke import TOKEN

RIG = build_detail_eye()


def coral(frame):
    """Zellen in der Farbe des Claude-Sterns, kräftiger als Haut und Schleimhaut."""
    r, g, b = frame.fg >> 16, frame.fg >> 8 & 255, frame.fg & 255
    return (r > 180) & (g > r * 0.45) & (g < r * 0.66) & (b < r * 0.48)


class DetailRenderTest(unittest.TestCase):
    def test_frame_sizes(self):
        for width, height in ((40, 14), (120, 40), (200, 68), (240, 20)):
            with self.subTest(size=(width, height)):
                lines = DetailRasterizer(RIG, width, height).render(Pose()).lines()
                self.assertEqual((len(lines), {len(x) for x in lines}), (height, {width}))

    def test_too_small_is_rejected(self):
        with self.assertRaises(ValueError):
            DetailRasterizer(RIG, 20, 5)

    def test_charsets_and_iris_colors(self):
        for charset in CHARSETS:
            for iris in IRIS_COLORS:
                frame = DetailRasterizer(RIG, 80, 27, charset, iris).render(Pose())
                allowed = set(GLYPH_SHAPES) if charset == "ascii" else {" ", "▀"}
                self.assertLessEqual({chr(c) for c in np.unique(frame.chars)}, allowed)

    def test_extreme_poses(self):
        raster = DetailRasterizer(RIG, 80, 27)
        for x in (-1, 0, 1):
            for y in (-1, 0, 1):
                for lid in (-0.25, 0.5, 1):
                    raster.render(Pose(x, y, lid, lid, pupil=1, brow=1))

    def test_same_pose_same_picture_despite_cache(self):
        raster = DetailRasterizer(RIG, 120, 40)
        first = raster.render(Pose())
        raster.render(Pose(gaze_x=1, upper_lid=1, lower_lid=1, brow=1))
        again = raster.render(Pose())
        for name in ("chars", "fg", "bg"):
            self.assertTrue(np.array_equal(getattr(first, name), getattr(again, name)))


class StarPupilTest(unittest.TestCase):
    def test_star_has_rays(self):
        """Auf einem Kreis um die Mitte wechseln sich die zwölf Strahlen und Lücken ab."""
        self.assertGreater(len(CLAUDE_STAR), 100)
        angles = np.linspace(0, 2 * np.pi, 720, endpoint=False)
        n = RIG.star.shape[0]
        ring = RIG.star[
            (n / 2 + np.sin(angles) * n * 0.33).astype(int),
            (n / 2 + np.cos(angles) * n * 0.33).astype(int),
        ] > 0.5
        self.assertEqual(int((ring & ~np.roll(ring, 1)).sum()), 12)

    def star_box(self, pose):
        frame = DetailRasterizer(RIG, 200, 68).render(pose)
        mask = coral(frame)[26:52, 60:140]
        return mask.sum(), np.median(np.argwhere(mask), axis=0)

    def test_star_grows_moves_and_hides(self):
        small, center = self.star_box(Pose(pupil=0))
        large, _ = self.star_box(Pose(pupil=1))
        self.assertGreater(large, small * 1.5)
        self.assertGreater(self.star_box(Pose(gaze_x=0.6))[1][1], center[1] + 10)
        closed = coral(DetailRasterizer(RIG, 200, 68).render(Pose(upper_lid=1, lower_lid=1)))
        self.assertLess(closed[24:46, 60:140].sum(), small * 0.1)


class DetailTerminalTest(unittest.TestCase):
    def test_diff_reproduces_frames_without_clearing(self):
        app = DetailApp(parse_args(["--size", "100x35", "--seed", "5"]))
        out = io.StringIO()
        terminal = CellTerminal(out)
        shape = (35, 100)
        chars, fg, bg = (np.zeros(shape, int) for _ in range(3))
        clears = 0
        for n in range(120):
            if n in (40, 80):
                app.handle("m")
            if n == 60:
                app.handle(" ")
            frame = app.frame(1 / 30)
            out.seek(0)
            out.truncate()
            terminal.present(frame)
            x = y = ink = paper = 0
            for args, command, char in TOKEN.findall(out.getvalue()):
                if char:
                    chars[y, x], fg[y, x], bg[y, x] = ord(char), ink, paper
                    x += 1
                elif command == "H":
                    y, x = (int(v) - 1 for v in args.split(";"))
                elif command == "J":
                    clears += 1
                    chars[:], fg[:], bg[:] = 32, 0, 0
                elif command == "m":
                    parts = [int(v) for v in args.split(";")]
                    if parts[0] == 0:
                        ink = paper = 0
                    elif parts[0] == 49:
                        paper = 0
                    else:
                        value = parts[2] << 16 | parts[3] << 8 | parts[4]
                        ink, paper = (value, paper) if parts[0] == 38 else (ink, value)
            visible = frame.chars != 32
            self.assertTrue(np.array_equal(chars, frame.chars), f"Zeichen, Bild {n}")
            self.assertTrue(np.array_equal(bg, frame.bg), f"Hintergrund, Bild {n}")
            self.assertTrue(np.array_equal(fg[visible], frame.fg[visible]), f"Farbe, Bild {n}")
        self.assertEqual(clears, 1)

    def test_every_key(self):
        app = DetailApp(parse_args(["--size", "80x28", "--seed", "1"]))
        for key in ("1", "2", "3", "4", "m", " ", "h", "0", "+", "-", "c", "b", "b", "p", "p",
                    "left", "right", "up", "down", "w", "a", "s", "d", "x", ""):
            app.handle(key)
            app.frame(1 / 30)
            self.assertTrue(app.running)
        app.handle("4")
        self.assertEqual(app.animator.mood.name, list(MOODS)[3])
        app.handle("q")
        self.assertFalse(app.running)

    def test_small_window_and_snapshot(self):
        app = DetailApp(parse_args([]))
        app.fixed_size = (40, 8)
        self.assertIn("Fenster zu klein", app.frame(0.1).lines()[0])
        stdout, sys.stdout = sys.stdout, io.StringIO()
        try:
            self.assertEqual(main(["--snapshot", "--size", "80x28"]), 0)
            text = sys.stdout.getvalue()
        finally:
            sys.stdout = stdout
        self.assertEqual(len(text.splitlines()), 27)


if __name__ == "__main__":
    unittest.main()
