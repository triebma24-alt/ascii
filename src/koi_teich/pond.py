"""Teichleben: Teichform, Schwimmverhalten, Futter, Wellenringe und Seerosen.

Koordinaten: Mitte (0, 0), y nach unten, halbe Bildhöhe = 1, halbe Bildbreite = `ratio`.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import numpy as np

from koi_teich.fish import KOI, SPECIES, Species, paint_skin

JOINTS = 12  # Glieder der Wirbelsäule
MAX_BEND = 0.20  # größter Knick zwischen zwei Gliedern
SHORE = 0.74  # ab hier drehen die Fische vom Ufer ab
MIN_KOI, MAX_KOI = 1, 14
FOOD_LIFE = 25.0
RING_LIFE = 3.2
MAX_RINGS, MAX_FOOD = 24, 40


@dataclass(frozen=True)
class Shape:
    """Teichumriss: abgerundetes Rechteck mit unregelmäßigem Rand."""

    ratio: float

    def level(self, x, y):
        """0 in der Mitte, 1 am Ufer, darüber an Land. Zahlen oder numpy-Felder."""
        a, b = np.abs(x) / (self.ratio * 0.90), np.abs(y) / 0.86
        angle = np.arctan2(y, x / self.ratio)
        wobble = 1 + 0.035 * np.sin(3 * angle + 0.8) + 0.025 * np.sin(5 * angle + 2.1)
        return (a ** 2.7 + b ** 2.7) ** (1 / 2.7) / wobble


@dataclass
class Pad:
    x: float
    y: float
    radius: float
    angle: float
    flower: bool
    phase: float


@dataclass
class Ring:
    x: float
    y: float
    strength: float
    age: float = 0.0


@dataclass
class Food:
    x: float
    y: float
    age: float = 0.0


@dataclass
class Fish:
    name: str
    species: Species
    length: float
    x: float
    y: float
    heading: float
    depth: float
    phase: float
    skin: np.ndarray
    speed: float = 0.0
    drive: float = 1.0
    drive_left: float = 0.0
    drift: float = 0.0  # gewünschte Kursänderung beim Umherstreifen
    panic: float = 0.0
    depth_goal: float = 0.3
    spine: list[tuple[float, float]] = field(default_factory=list)

    def reset_spine(self) -> None:
        step = self.length / JOINTS
        dx, dy = math.cos(self.heading) * step, math.sin(self.heading) * step
        self.spine = [(self.x - dx * i, self.y - dy * i) for i in range(JOINTS + 1)]

    def follow(self) -> None:
        """Zieht die Wirbelsäule hinter dem Kopf her, ohne sie zu knicken."""
        step = self.length / JOINTS
        px, py, angle = self.x, self.y, self.heading
        spine = [(px, py)]
        for ox, oy in self.spine[1:]:
            want = math.atan2(py - oy, px - ox)
            angle += max(-MAX_BEND, min(MAX_BEND, _wrap(want - angle)))
            px, py = px - math.cos(angle) * step, py - math.sin(angle) * step
            spine.append((px, py))
        self.spine = spine


def _wrap(angle: float) -> float:
    return (angle + math.pi) % math.tau - math.pi


class Pond:
    def __init__(self, ratio: float = 1.6, koi: int = 7, seed: int | None = None) -> None:
        self.rng = random.Random(seed)
        self.shape = Shape(ratio)
        self.time = 0.0
        self.rain = False
        self.lure: tuple[float, float] | None = None  # Mauszeiger
        self.rings: list[Ring] = []
        self.food: list[Food] = []
        self.fish: list[Fish] = []
        self._koi_added = 0
        for _ in range(max(MIN_KOI, min(MAX_KOI, koi))):
            self.add_koi()
        for name, count in (("goldfisch", 3), ("schleierschwanz", 2), ("wels", 1), ("elritze", 14)):
            home = self._free_spot()
            for _ in range(count):
                fish = self._spawn(name)
                if fish.species.schooling:
                    fish.x = home[0] + self.rng.uniform(-0.15, 0.15)
                    fish.y = home[1] + self.rng.uniform(-0.15, 0.15)
                    fish.reset_spine()
        self.pads = self._plant()

    # --- Bestand ----------------------------------------------------------------

    @property
    def koi_count(self) -> int:
        return sum(fish.name in KOI for fish in self.fish)

    def add_koi(self) -> None:
        if self.koi_count < MAX_KOI:
            self._spawn(KOI[self._koi_added % len(KOI)])
            self._koi_added += 1

    def remove_koi(self) -> None:
        if self.koi_count > MIN_KOI:
            last = max(i for i, fish in enumerate(self.fish) if fish.name in KOI)
            del self.fish[last]
            self._koi_added -= 1

    def _free_spot(self) -> tuple[float, float]:
        while True:
            x = self.rng.uniform(-1, 1) * self.shape.ratio
            y = self.rng.uniform(-1, 1)
            if self.shape.level(x, y) < 0.7:
                return x, y

    def _spawn(self, name: str) -> Fish:
        species, rng = SPECIES[name], self.rng
        x, y = self._free_spot()
        fish = Fish(
            name, species, rng.uniform(*species.length), x, y,
            heading=rng.uniform(-math.pi, math.pi), depth=rng.uniform(*species.depth),
            phase=rng.uniform(0, math.tau),
            skin=paint_skin(name, np.random.default_rng(rng.getrandbits(32))),
            speed=species.speed,
        )
        fish.depth_goal = fish.depth
        fish.reset_spine()
        self.fish.append(fish)
        return fish

    def _plant(self) -> list[Pad]:
        """Seerosen in zwei Ufernähe-Gruppen; die Mitte bleibt für die Fische frei."""
        layout = (
            (-0.70, -0.52, 0.19, True), (-0.53, -0.66, 0.13, False), (-0.80, -0.22, 0.14, False),
            (-0.55, -0.36, 0.10, False), (0.66, 0.55, 0.20, True), (0.80, 0.27, 0.14, False),
            (0.50, 0.68, 0.13, False), (0.67, 0.24, 0.09, False), (0.72, -0.62, 0.13, True),
        )
        rng = self.rng
        pads = []
        for x, y, radius, flower in layout:
            x *= self.shape.ratio
            # So weit einrücken, dass kein Blatt über die Ufersteine ragt.
            norm = math.hypot(x, y)
            while self.shape.level(x + x / norm * radius, y + y / norm * radius) > 0.94:
                x, y = x * 0.98, y * 0.98
            pads.append(Pad(x, y, radius, rng.uniform(0, math.tau), flower, rng.uniform(0, 6)))
        return pads

    # --- Eingriffe --------------------------------------------------------------

    def splash(self, x: float, y: float, strength: float = 1.0) -> None:
        self.rings.append(Ring(x, y, strength))
        del self.rings[:-MAX_RINGS]

    def feed(self, x: float | None = None, y: float | None = None) -> None:
        """Streut Futter an einer Stelle oder irgendwo in den Teich."""
        if x is None or y is None:
            x, y = self._free_spot()
        for _ in range(6):
            fx, fy = x + self.rng.gauss(0, 0.06), y + self.rng.gauss(0, 0.06)
            if self.shape.level(fx, fy) < 0.9:
                self.food.append(Food(fx, fy))
        del self.food[:-MAX_FOOD]
        self.splash(x, y, 0.7)

    def scare(self, x: float = 0.0, y: float = 0.0) -> None:
        """Klopfen aufs Wasser: Die Fische schießen davon."""
        self.splash(x, y, 1.6)
        for fish in self.fish:
            away = math.atan2(fish.y - y, fish.x - x)
            fish.panic = self.rng.uniform(0.7, 1.3)
            fish.drift = _wrap(away - fish.heading)

    def resize(self, ratio: float) -> None:
        """Passt den Teich an ein neues Fenster an; die Fische rücken mit."""
        scale = ratio / self.shape.ratio
        if abs(scale - 1) < 1e-6:
            return
        self.shape = Shape(ratio)
        for thing in (*self.pads, *self.food, *self.rings, *self.fish):
            thing.x *= scale
        for fish in self.fish:
            fish.reset_spine()

    # --- Bewegung ---------------------------------------------------------------

    def update(self, dt: float) -> None:
        self.time += dt
        rng = self.rng
        for ring in self.rings:
            ring.age += dt
        self.rings = [ring for ring in self.rings if ring.age < RING_LIFE]
        for food in self.food:
            food.age += dt
        self.food = [food for food in self.food if food.age < FOOD_LIFE]
        if self.rain and rng.random() < 9 * dt:
            self.splash(*self._free_spot(), rng.uniform(0.35, 0.7))
        school = [fish for fish in self.fish if fish.species.schooling]
        for fish in self.fish:
            self._swim(fish, school, dt)

    def _swim(self, fish: Fish, school: list[Fish], dt: float) -> None:
        rng, kind = self.rng, fish.species
        cos, sin = math.cos(fish.heading), math.sin(fish.heading)
        fish.panic = max(0.0, fish.panic - dt)
        fish.drive_left -= dt
        if fish.drive_left <= 0:
            # Kois wechseln zwischen kräftigen Zügen und ruhigem Gleiten.
            fish.drive = rng.choice((0.45, 0.8, 1.0, 1.5))
            fish.drive_left = rng.uniform(1.0, 4.0)
            fish.depth_goal = rng.uniform(*kind.depth)
        if not fish.panic:
            fish.drift += (rng.gauss(0, 1.6) * math.sqrt(dt)) - fish.drift * 0.7 * dt
        wish_x = math.cos(fish.heading + fish.drift)
        wish_y = math.sin(fish.heading + fish.drift)
        hurry = 1.0

        level = float(self.shape.level(fish.x + cos * fish.length * 0.4,
                                       fish.y + sin * fish.length * 0.4))
        if level > SHORE:
            push = (level - SHORE) * 14
            norm = math.hypot(fish.x / self.shape.ratio, fish.y) or 1.0
            wish_x -= push * fish.x / self.shape.ratio / norm
            wish_y -= push * fish.y / norm

        for other in school if kind.schooling else self.fish:
            if other is fish or (not kind.schooling and other.species.schooling):
                continue
            if kind.schooling:
                dx, dy, room, force = other.x - fish.x, other.y - fish.y, 0.075, 1.6
            else:
                # Abstand vom eigenen Kopf zur Körpermitte des anderen
                middle = other.spine[JOINTS // 3]
                dx, dy = middle[0] - fish.x, middle[1] - fish.y
                room, force = (fish.length + other.length) * 0.52, 3.2
            gap = math.hypot(dx, dy) or 1e-6
            if gap < room:
                force *= 1 - gap / room
                wish_x -= force * dx / gap
                wish_y -= force * dy / gap
            elif kind.schooling and gap < 0.7:
                wish_x += 0.10 * dx / gap + 0.09 * math.cos(other.heading)
                wish_y += 0.10 * dy / gap + 0.09 * math.sin(other.heading)

        if not fish.panic:
            target = self._nearest_food(fish)
            if target is not None:
                dx, dy = target.x - fish.x, target.y - fish.y
                gap = math.hypot(dx, dy) or 1e-6
                if gap < 0.05 + fish.length * 0.08:
                    self.food.remove(target)
                    self.splash(target.x, target.y, 0.45)
                pull = 2.6 * kind.appetite
                wish_x += pull * dx / gap
                wish_y += pull * dy / gap
                hurry = 1 + 1.3 * kind.appetite * min(1.0, gap * 3)
                fish.depth_goal = kind.depth[0]
            elif self.lure is not None:
                dx, dy = self.lure[0] - fish.x, self.lure[1] - fish.y
                gap = math.hypot(dx, dy) or 1e-6
                if 0.25 < gap < 1.1:  # neugierig, aber mit Abstand
                    wish_x += 0.55 * kind.appetite * dx / gap
                    wish_y += 0.55 * kind.appetite * dy / gap

        turn = _wrap(math.atan2(wish_y, wish_x) - fish.heading)
        limit = kind.turn * (2.2 if fish.panic else 1.0)
        fish.heading = _wrap(fish.heading + max(-limit, min(limit, turn * 2.2)) * dt)
        goal = kind.speed * (3.6 if fish.panic else fish.drive * hurry)
        fish.speed += (goal - fish.speed) * min(1.0, dt * (6 if goal > fish.speed else 1.2))
        fish.depth += (fish.depth_goal - fish.depth) * min(1.0, 0.5 * dt)

        fish.x += math.cos(fish.heading) * fish.speed * dt
        fish.y += math.sin(fish.heading) * fish.speed * dt
        level = float(self.shape.level(fish.x, fish.y))
        if level > 0.88:  # niemand strandet
            fish.x *= 0.88 / level
            fish.y *= 0.88 / level
        # Schneller schwimmen heißt schneller mit dem Schwanz schlagen.
        fish.phase += dt * (1.8 + 9 * fish.speed / (fish.length + 0.2))
        fish.follow()

    def _nearest_food(self, fish: Fish) -> Food | None:
        near = min(self.food, key=lambda f: math.hypot(f.x - fish.x, f.y - fish.y), default=None)
        if near is None or math.hypot(near.x - fish.x, near.y - fish.y) > 1.6 * fish.species.appetite:
            return None
        return near
