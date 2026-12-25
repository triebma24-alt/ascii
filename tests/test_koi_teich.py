"""Tests für den Koi-Teich (benötigt numpy)."""

import contextlib
import io
import math
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "src"), str(Path(__file__).parent)]

try:
    import numpy as np
except ImportError as error:
    raise unittest.SkipTest("numpy fehlt") from error

from eye_claude.renderer import CellTerminal
from eye_claude.shapes import GLYPH_SHAPES
from koi_teich.fish import KOI, SPECIES, paint_skin
from koi_teich.main import PondApp, main, parse_args
from koi_teich.pond import FOOD_LIFE, JOINTS, MAX_KOI, MAX_RINGS, MIN_KOI, RING_LIFE, Pond
from koi_teich.renderer import CHARSETS, LIGHTS, PondRasterizer
from koi_teich.window import SmoothTerminal
from test_smoke import TOKEN


def app(*args):
    pond_app = PondApp(parse_args(["--size", "80x30", "--seed", "1", "--no-mouse", *args]))
    pond_app.frame(0.04)
    return pond_app


def swim(pond, seconds, dt=0.05):
    for _ in range(int(seconds / dt)):
        pond.update(dt)


class PondTest(unittest.TestCase):
    def test_all_species_live_in_the_pond(self):
        self.assertEqual({fish.name for fish in Pond(koi=6, seed=1).fish}, set(SPECIES))

    def test_fish_stay_in_the_water_and_in_one_piece(self):
        for ratio in (0.8, 1.6, 4.0):
            pond = Pond(ratio, koi=9, seed=2)
            for step in range(1200):
                pond.update(0.05)
                if step == 600:
                    pond.scare()
                for fish in pond.fish:
                    self.assertLess(pond.shape.level(fish.x, fish.y), 0.95)
                    self.assertEqual(len(fish.spine), JOINTS + 1)
            for fish in pond.fish:
                for a, b in zip(fish.spine, fish.spine[1:]):
                    self.assertAlmostEqual(math.dist(a, b), fish.length / JOINTS, places=6)

    def test_fish_really_swim(self):
        pond = Pond(seed=3)
        before = [(fish.x, fish.y) for fish in pond.fish]
        swim(pond, 4)
        moved = [math.dist(a, (fish.x, fish.y)) for a, fish in zip(before, pond.fish)]
        self.assertGreater(min(moved), 0.01)
        self.assertGreater(sum(moved) / len(moved), 0.2)

    def test_same_seed_same_pond(self):
        a, b = Pond(seed=5), Pond(seed=5)
        swim(a, 3), swim(b, 3)
        self.assertEqual([(f.x, f.y) for f in a.fish], [(f.x, f.y) for f in b.fish])

    def test_food_attracts_and_gets_eaten(self):
        pond = Pond(seed=4)
        pond.feed(0, 0)
        amount = len(pond.food)
        self.assertGreater(amount, 0)
        swim(pond, 12)
        self.assertLess(len(pond.food), amount)
        swim(pond, FOOD_LIFE)
        self.assertEqual(pond.food, [])

    def test_scared_fish_flee(self):
        pond = Pond(seed=6)
        pond.scare(0, 0)
        swim(pond, 0.5)
        for fish in pond.fish:
            self.assertGreater(fish.speed, fish.species.speed * 1.5)

    def test_mouse_attracts_koi(self):
        def distance(lure):
            pond = Pond(seed=7)
            total = 0
            for _ in range(300):
                pond.lure = lure
                pond.update(0.05)
                total += sum(math.hypot(f.x - 0.3, f.y) for f in pond.fish if f.name in KOI)
            return total

        self.assertLess(distance((0.3, 0.0)), distance(None))

    def test_minnows_school(self):
        pond = Pond(seed=8)
        swim(pond, 40)
        school = [fish for fish in pond.fish if fish.species.schooling]
        gaps = [min(math.hypot(a.x - b.x, a.y - b.y) for b in school if b is not a) for a in school]
        self.assertLess(sorted(gaps)[len(gaps) // 2], 0.25)

    def test_koi_count_has_limits(self):
        pond = Pond(koi=7, seed=1)
        others = len(pond.fish) - pond.koi_count
        for _ in range(20):
            pond.add_koi()
        self.assertEqual(pond.koi_count, MAX_KOI)
        for _ in range(20):
            pond.remove_koi()
        self.assertEqual((pond.koi_count, len(pond.fish)), (MIN_KOI, MIN_KOI + others))

    def test_rain_and_rings_are_bounded(self):
        pond = Pond(seed=1)
        pond.rain = True
        swim(pond, 10)
        self.assertTrue(0 < len(pond.rings) <= MAX_RINGS)
        pond.rain = False
        pond.food.clear()
        swim(pond, RING_LIFE + 0.2)
        self.assertEqual(pond.rings, [])

    def test_skins_differ_per_fish(self):
        for name in SPECIES:
            skin = paint_skin(name, np.random.default_rng(1))
            self.assertTrue(np.isfinite(skin).all() and skin.min() >= 0, name)
        a, b = (paint_skin("kohaku", np.random.default_rng(n)) for n in (1, 2))
        self.assertFalse(np.array_equal(a, b))


class PondRenderTest(unittest.TestCase):
    def test_sizes_charsets_and_lights(self):
        for width, height in ((40, 14), (120, 40), (200, 20), (60, 70)):
            for charset in CHARSETS:
                for light in LIGHTS:
                    raster = PondRasterizer(width, height, charset, light)
                    frame = raster.render(Pond(raster.ratio, seed=1))
                    self.assertEqual(frame.chars.shape, (height, width))
                    allowed = set(GLYPH_SHAPES) | {" "} if charset == "ascii" else {" ", "▀"}
                    self.assertLessEqual({chr(c) for c in np.unique(frame.chars)}, allowed)

    def test_too_small_is_rejected(self):
        with self.assertRaises(ValueError):
            PondRasterizer(20, 5)

    def test_every_fish_is_visible_on_the_water(self):
        raster = PondRasterizer(160, 50, light="tag")
        pond = Pond(raster.ratio, koi=6, seed=1)
        pond.pads, everyone = [], pond.fish
        for fish in everyone:
            pond.fish = []
            empty = raster.picture(pond)
            pond.fish = [fish]
            changed = np.abs(raster.picture(pond) - empty).max(0) > 0.05
            self.assertGreater(changed.sum(), 20, fish.name)

    def test_night_is_darker_than_day(self):
        raster = PondRasterizer(100, 32)
        pond = Pond(raster.ratio, seed=1)
        mean = {}
        for light in LIGHTS:
            raster.set_light(light)
            mean[light] = raster.picture(pond).mean()
        self.assertGreater(mean["tag"], mean["abend"])
        self.assertGreater(mean["abend"], mean["nacht"])

    def test_corners_fade_to_black(self):
        picture = PondRasterizer(200, 62).picture(Pond(1.6, seed=1))
        for y in (0, -1):
            for x in (0, -1):
                self.assertLess(picture[:, y, x].max(), 0.08)

    def test_paused_pond_stands_still(self):
        pond_app = app()
        pond_app.handle("p")
        for _ in range(3):  # abwechselnd gezeichnete Fische einschwingen lassen
            first = pond_app.frame(0.04)
        again = pond_app.frame(0.04)
        for name in ("chars", "fg", "bg"):
            self.assertTrue(np.array_equal(getattr(first, name), getattr(again, name)))


class PondTerminalTest(unittest.TestCase):
    def test_diff_reproduces_frames_without_clearing(self):
        pond_app = app("--rain")
        terminal = CellTerminal(io.StringIO())
        shown = {}
        for number in range(8):
            frame = pond_app.frame(0.04)
            data = terminal.diff(frame)
            terminal.front = frame
            self.assertEqual("\x1b[2J" in data, number == 0)
            x = y = 0
            for token in TOKEN.finditer(data):
                text = token.group()
                if text.endswith("H") and text.startswith("\x1b"):
                    y, x = (int(n) - 1 for n in text[2:-1].split(";"))
                elif not text.startswith("\x1b"):
                    for char in text:
                        shown[y, x] = char
                        x += 1
            lines = ["".join(shown.get((r, c), " ") for c in range(80)) for r in range(30)]
            self.assertEqual(lines, frame.lines())


    def test_background_writing_keeps_order_and_reports_errors(self):
        pond_app, direct = app(), CellTerminal(io.StringIO())
        smooth = SmoothTerminal(io.StringIO())
        smooth.enter(), direct.enter()
        for _ in range(6):
            frame = pond_app.frame(0.04)
            smooth.present(frame), direct.present(frame)
        smooth.leave(), direct.leave()
        self.assertEqual(smooth.stream.getvalue(), direct.stream.getvalue())

        broken = SmoothTerminal(io.StringIO())
        broken._write = lambda data: 1 / 0
        broken.present(pond_app.frame(0.04))
        with self.assertRaises(ZeroDivisionError):
            broken.leave()


class PondAppTest(unittest.TestCase):
    def test_keys(self):
        pond_app = app()
        pond = pond_app.pond
        pond.food.clear()
        pond_app.handle("f")
        self.assertTrue(pond.food)
        pond_app.handle(" ")
        self.assertTrue(all(fish.panic for fish in pond.fish))
        for key, value in (("+", 8), ("-", 7), ("-", 6)):
            pond_app.handle(key)
            self.assertEqual(pond.koi_count, value)
        pond_app.handle("r")
        self.assertTrue(pond.rain)
        for key in ("t", "b", "m", "p", "x", ""):
            pond_app.handle(key)
            pond_app.frame(0.04)
        self.assertEqual((pond_app.light, pond_app.charset), ("nacht", "blocks"))
        pond_app.handle("q")
        self.assertFalse(pond_app.running)

    def test_click_feeds_once_at_the_pointer(self):
        pond_app = app()
        pond_app.follow = True
        pond_app.pond.food.clear()
        pond_app.mouse = lambda: (0.5, 0.48, True)
        pond_app.frame(0.001)
        first = len(pond_app.pond.food)
        pond_app.frame(0.001)
        self.assertGreater(first, 0)
        self.assertLessEqual(len(pond_app.pond.food), first)
        for food in pond_app.pond.food:
            self.assertLess(math.hypot(food.x, food.y), 0.4)
        pond_app.mouse = lambda: (0.01, 0.01, True)  # an Land
        pond_app.frame(0.001)
        self.assertIsNone(pond_app.pond.lure)

    def test_resize_moves_the_pond_along(self):
        pond_app = app()
        for size in ((160, 50), (60, 40), (30, 8), (100, 30)):
            pond_app.fixed_size = size
            frame = pond_app.frame(0.04)
            self.assertEqual((frame.width, frame.height), size)
        for fish in pond_app.pond.fish:
            self.assertLess(pond_app.pond.shape.level(fish.x, fish.y), 1)

    def test_snapshot(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["--snapshot", "--size", "80x30", "--seed", "1"]), 0)
        self.assertEqual(len(out.getvalue().splitlines()), 29)


if __name__ == "__main__":
    unittest.main()
