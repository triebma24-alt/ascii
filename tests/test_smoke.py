"""Smoke-Tests: Bildgrößen, Rendering, Bewegung und Terminal-Diff."""

import io
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from eye_anim.layers import IRIS_COLORS, RAMPS, build_eye
from eye_anim.main import App, main, parse_args
from eye_anim.renderer import EyeRasterizer, Frame, TerminalRenderer
from eye_anim.states import MOODS, Animator, Pose, blink_curve

RIG = build_eye()
TOKEN = re.compile(r"\x1b\[(\??[\d;]*)([A-Za-z])|(.)", re.S)


class Screen:
    """Winziges Terminal, das genau die verwendeten Escape-Codes versteht."""

    def __init__(self, width, height):
        self.width, self.height = width, height
        self.x = self.y = self.clears = 0
        self.pen = -1
        self.wipe()

    def wipe(self):
        self.cells = [[(" ", -1)] * self.width for _ in range(self.height)]

    def feed(self, data):
        for args, command, char in TOKEN.findall(data):
            if char:
                self.cells[self.y][self.x] = (char, -1 if char == " " else self.pen)
                self.x += 1
            elif command == "H":
                self.y, self.x = (int(n) - 1 for n in args.split(";"))
            elif command == "J":
                self.clears += 1
                self.wipe()
            elif command == "m":
                parts = [int(n) for n in args.split(";")]
                self.pen = -1 if len(parts) == 1 else parts[2] << 16 | parts[3] << 8 | parts[4]


def cells(frame):
    pairs = [(c, -1 if c == " " else k) for c, k in zip(frame.chars, frame.colors)]
    return [pairs[y * frame.width:(y + 1) * frame.width] for y in range(frame.height)]


class RenderTest(unittest.TestCase):
    def test_frame_sizes(self):
        for width, height in ((40, 15), (80, 23), (100, 29), (130, 45), (200, 20)):
            with self.subTest(size=(width, height)):
                lines = EyeRasterizer(RIG, width, height).render(Pose()).lines()
                self.assertEqual(len(lines), height)
                self.assertEqual({len(line) for line in lines}, {width})

    def test_too_small_is_rejected(self):
        with self.assertRaises(ValueError):
            EyeRasterizer(RIG, 20, 5)

    def test_charsets_and_iris_colors(self):
        for charset, ramp in RAMPS.items():
            for iris in IRIS_COLORS:
                frame = EyeRasterizer(RIG, 80, 23, charset, iris).render(Pose())
                self.assertLessEqual(set(frame.chars), set(ramp) | set(r"#*=_-|/\ "))

    def test_extreme_poses(self):
        raster = EyeRasterizer(RIG, 60, 20)
        for x in (-1, 0, 1):
            for y in (-1, 0, 1):
                for lid in (-0.25, 0.5, 1):
                    raster.render(Pose(gaze_x=x, gaze_y=y, upper_lid=lid, lower_lid=lid, brow=1))

    def test_blink_covers_the_eyeball(self):
        raster = EyeRasterizer(RIG, 100, 29)

        def bright(lid):
            frame = raster.render(Pose(upper_lid=lid, lower_lid=lid))
            return sum(c in "%@" for c in frame.chars)

        opened, half, closed = bright(0), bright(0.55), bright(1)
        self.assertGreater(opened, half)
        self.assertGreater(half, closed)
        self.assertEqual(closed, 0)

    def test_pupil_and_glint_react(self):
        raster = EyeRasterizer(RIG, 100, 29)

        def dark(pupil):
            chars = raster.render(Pose(pupil=pupil)).chars
            return sum(chars[y * 100 + x] == " " for y in range(12, 22) for x in range(38, 64))

        self.assertGreater(dark(1.0), dark(0.0) + 20)
        self.assertNotEqual(
            raster.render(Pose()).chars, raster.render(Pose(glint_y=0.1)).chars
        )


class MotionTest(unittest.TestCase):
    def test_blink_curve(self):
        self.assertEqual(blink_curve(0), 0)
        self.assertEqual(blink_curve(0.35), 1)
        self.assertEqual(blink_curve(1), 0)

    def test_moods_stay_in_range_and_move(self):
        for name in MOODS:
            with self.subTest(mood=name):
                eye = Animator(name, seed=3)
                poses = [eye.update(1 / 30) for _ in range(30 * 60)]
                for pose in poses:
                    self.assertTrue(-1 <= pose.gaze_x <= 1 and -1 <= pose.gaze_y <= 1)
                    self.assertTrue(-0.25 <= pose.upper_lid <= 1 and 0 <= pose.pupil <= 1)
                self.assertGreater(max(p.upper_lid for p in poses), 0.95)
                self.assertGreater(len({round(p.gaze_x, 2) for p in poses}), 10)

    def test_light_changes_pupil(self):
        sizes = []
        for delta in (0.5, -0.5):
            eye = Animator("ruhig", seed=1)
            eye.change_light(delta)
            for _ in range(90):
                pose = eye.update(1 / 30)
            sizes.append(pose.pupil)
        self.assertLess(sizes[0] + 0.3, sizes[1])

    def test_two_keys_look_diagonally(self):
        app = App(parse_args(["--size", "80x24", "--seed", "1"]))
        for key in ("left", "left", "up", "up"):
            app.handle(key)
        for _ in range(30):
            app.frame(1 / 30)
        self.assertLess(app.pose.gaze_x, -0.8)
        self.assertLess(app.pose.gaze_y, -0.8)


class TerminalTest(unittest.TestCase):
    def test_diff_reproduces_frames_without_clearing(self):
        app = App(parse_args(["--size", "80x24", "--seed", "5"]))
        out = io.StringIO()
        terminal = TerminalRenderer(out)
        screen = Screen(80, 24)
        for n in range(150):
            if n in (40, 80):
                app.handle("m")
            if n == 60:
                app.handle(" ")
            frame = app.frame(1 / 30)
            out.seek(0)
            out.truncate()
            terminal.present(frame)
            screen.feed(out.getvalue())
            self.assertEqual(screen.cells, cells(frame), f"Bild {n}")
        self.assertEqual(screen.clears, 1)

    def test_identical_frame_writes_nothing(self):
        out = io.StringIO()
        terminal = TerminalRenderer(out)
        frame = EyeRasterizer(RIG, 80, 23).render(Pose())
        self.assertGreater(terminal.present(frame), 0)
        self.assertEqual(terminal.present(frame), 0)

    def test_small_window_shows_hint(self):
        app = App(parse_args([]))
        app.fixed_size = (30, 8)
        self.assertIsInstance(app.frame(0.1), Frame)
        self.assertIn("Fenster zu klein", app.frame(0.1).lines()[0])

    def test_snapshot(self):
        stdout, sys.stdout = sys.stdout, io.StringIO()
        try:
            self.assertEqual(main(["--snapshot", "--size", "80x24"]), 0)
            text = sys.stdout.getvalue()
        finally:
            sys.stdout = stdout
        self.assertEqual(len(text.splitlines()), 23)


if __name__ == "__main__":
    unittest.main()
