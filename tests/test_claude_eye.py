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
from eye_claude.motifs import MOTIFS
from eye_claude.renderer import CHARSETS, IRISES, CellTerminal, DetailRasterizer
from eye_claude.shapes import CLAUDE_STAR, GLYPH_SHAPES
from eye_claude.window import gaze_toward
from test_smoke import TOKEN

RIG = build_detail_eye()


def coral(frame):
    """Zellen in der gedämpften Farbe des Claude-Sterns, viel heller als Haut."""
    r, g, b = frame.fg >> 16, frame.fg >> 8 & 255, frame.fg & 255
    lit = frame.bg >> 16 > 55  # Haut und geschlossenes Lid sind viel dunkler
    return lit & (r > 110) & (g > r * 0.58) & (g < r * 0.80) & (b > r * 0.45) & (b < r * 0.74)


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
            for iris in IRISES:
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


class DarkLookTest(unittest.TestCase):
    def setUp(self):
        self.image = DetailRasterizer(RIG, 200, 68).render(Pose())

    def light(self, rows, cols):
        bg = self.image.bg[rows, cols]
        return np.maximum(np.maximum(bg >> 16, bg >> 8 & 255), bg & 255) / 255

    def test_skin_fades_into_black(self):
        everything = slice(None)
        for rows, cols in ((0, everything), (-1, everything), (everything, 0), (everything, -1)):
            self.assertEqual(self.light(rows, cols).max(), 0)
            self.assertEqual(set(np.atleast_1d(self.image.chars[rows, cols])), {32})
        # Nirgends eine harte Kante: Nachbarzellen im Randbereich ähneln sich.
        self.assertLess(np.abs(np.diff(self.light(slice(None), slice(0, 24)), axis=1)).max(), 0.05)

    def test_iris_outshines_skin(self):
        skin = self.light(slice(58, 64), slice(60, 140)).mean()
        iris = np.percentile(self.light(slice(30, 52), slice(74, 130)), 90)
        self.assertLess(skin, 0.12)
        self.assertGreater(iris, 0.35)


class MouseTest(unittest.TestCase):
    RECT = (1000, 500, 2000, 1200)

    def test_direction(self):
        self.assertEqual(gaze_toward((1500, 850), self.RECT), (0, 0))
        x, y = gaze_toward((0, 0), self.RECT)
        self.assertTrue(-1 < x < -0.6 and -1 < y < -0.3)
        near, far = (gaze_toward((1500 + d, 850), self.RECT)[0] for d in (100, 3000))
        self.assertTrue(0.2 < near < 0.6 and 0.98 < far < 1)

    def test_app_follows_until_switched_off(self):
        app = DetailApp(parse_args(["--size", "60x20", "--seed", "1"]))

        def settle(cursor, frames=40):
            app.cursor = lambda: cursor
            for _ in range(frames):
                app.frame(1 / 30)
            return app.pose.gaze_x

        self.assertGreater(settle((0.9, 0)), 0.8)
        self.assertLess(settle((-0.9, 0)), -0.8)
        for _ in range(4):
            app.handle("right")
        self.assertGreater(settle((-0.9, 0)), 0.8)  # Taste hat kurz Vorrang
        self.assertLess(settle((-0.9, 0), 90), -0.8)
        app.handle("f")
        app.handle("0")
        self.assertLess(abs(settle((-0.9, 0))), 0.1)
        app.cursor = lambda: None  # kein Mauszeiger verfügbar
        app.handle("f")
        app.frame(1 / 30)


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


class SpinTest(unittest.TestCase):
    def setUp(self):
        self.raster = DetailRasterizer(RIG, 200, 68)

    def test_characters_circle_but_shape_stays(self):
        a, b = (self.raster.render(Pose(), spin) for spin in (0.0, 0.5))
        changed = np.argwhere(a.chars != b.chars)
        self.assertGreater(len(changed), 60)
        # Nur im Stern: alles liegt nah an der Irismitte (Zelle 101, 39).
        away = np.hypot((changed[:, 1] - 101) / 2, changed[:, 0] - 39)
        self.assertLess(away.max(), 12)

        def shape(frame):
            return (frame.bg >> 16)[26:52, 80:124] > 50

        self.assertGreater((shape(a) == shape(b)).mean(), 0.97)

    def test_full_turn_returns_to_start(self):
        a, b = (self.raster.render(Pose(), spin) for spin in (0.1, 0.1 + 2 * np.pi))
        self.assertGreater((a.chars == b.chars).mean(), 0.999)

    def test_app_spins_and_pause_stops(self):
        app = DetailApp(parse_args(["--size", "60x20", "--seed", "1"]))
        app.frame(0.1)
        before = app.spin
        app.frame(0.1)
        self.assertGreater(app.spin, before)
        app.handle("p")
        before = app.spin
        app.frame(0.1)
        self.assertEqual(app.spin, before)


class MotifTest(unittest.TestCase):
    def test_motifs_differ_move_and_stay_inside_the_iris(self):
        raster = DetailRasterizer(RIG, 200, 68)
        plain = raster.render(Pose()).bg
        seen = []
        for name in MOTIFS:
            with self.subTest(motif=name), np.errstate(all="raise", under="ignore"):
                raster.set_iris(name)
                first = raster.render(Pose(), 0.0, 0.0).bg
                later = raster.render(Pose(), 0.0, 1.5).bg
                self.assertGreater((first != later).sum(), 60)
                y, x = np.nonzero(first != plain)
                self.assertLess(np.hypot((x - 101) / 2, y - 39).max(), 18)
                for other in seen:
                    self.assertGreater((first != other).sum(), 300)
                seen.append(first)
                for pupil in (0, 1):  # auch nach langer Laufzeit und in Extremen
                    raster.render(Pose(gaze_x=1, gaze_y=-1, pupil=pupil), 6.0, 90000.0)

    def test_pupil_reacts_without_star(self):
        for name in ("yinyang", "drache"):
            raster = DetailRasterizer(RIG, 200, 68, iris=name)
            a, b = (raster.render(Pose(pupil=p)).bg for p in (0, 1))
            self.assertGreater((a != b).sum(), 40)

    def test_keys_switch_colors_and_motifs(self):
        app = DetailApp(parse_args(["--size", "80x28", "--iris", "koi"]))
        app.frame(0.1)
        raster = app._raster
        seen = []
        for _ in MOTIFS:
            app.handle("i")
            seen.append(app.iris)
            app.frame(0.1)
        self.assertEqual(sorted(seen), sorted(MOTIFS))
        self.assertEqual(app.iris, "koi")
        app.handle("c")
        self.assertEqual(app.iris, "blau")
        app.handle("c")
        self.assertEqual(app.iris, "grün")
        self.assertIs(app._raster, raster)  # Wechsel ohne Neuberechnung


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
        for key in ("1", "2", "3", "4", "m", " ", "h", "0", "+", "-", "c", "i", "b", "b", "p", "p",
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
