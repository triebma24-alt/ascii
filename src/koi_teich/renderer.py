"""Bildaufbau: Teich -> Bildpunkte -> passende ASCII-Zeichen.

Jede Terminalzelle wird mit 2 x 4 Bildpunkten berechnet, danach wird das Zeichen mit der
ähnlichsten Dichte und Form gewählt. Farbbilder haben die Form [Kanal, y, x].
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from eye_claude.renderer import CellFrame
from eye_claude.shapes import GLYPH_SHAPES
from koi_teich.fish import SKIN_LENGTH, SKIN_WIDTH, Array, F, Species, girth_profile, smooth_noise
from koi_teich.pond import FOOD_LIFE, JOINTS, RING_LIFE, Fish, Food, Pad, Pond, Ring, Shape

MIN_WIDTH, MIN_HEIGHT = 40, 14
SUB_X, SUB_Y = 2, 4
CHARSETS = ("ascii", "blocks")
TAIL_JOINTS = 4
PROFILE = girth_profile()
FINS = ((0.27, 1.0), (0.60, 0.55))  # Brust- und Bauchflossen: Ansatz und Größe
CALM = 0.30  # langsamere Fische kommen mit jedem zweiten Bild aus
MERGE = ((2, 0.070), (4, 0.050), (8, 0.035))  # Zellen pro Stück und erlaubter Unterschied
MAX_RUNS = 0.22  # höchstens so viele Farbwechsel pro Zelle, sonst ruckelt die Konsole
KEEP_COLOR = 0.035  # kleinere Farbänderungen einer Zelle werden nicht neu gezeichnet
KEEP_GLYPH = 0.20  # so viel besser muss ein neues Zeichen passen


@dataclass(frozen=True)
class Light:
    """Lichtstimmung: Farbe der Umgebung, der Fische und der Lichtnetze am Grund."""

    scene: tuple[float, float, float]
    fish: tuple[float, float, float]
    caustics: float
    fireflies: float = 0.0


LIGHTS = {
    "tag": Light((1.0, 1.0, 1.0), (1.08, 1.06, 1.02), 0.20),
    "abend": Light((0.74, 0.66, 0.70), (1.10, 0.98, 0.90), 0.15, 0.5),
    "nacht": Light((0.24, 0.32, 0.50), (0.86, 0.90, 1.04), 0.10, 1.0),
}


def _step(x: Array, low: float, high: float) -> Array:
    t = np.clip((x - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def _rgb(color) -> Array:
    return np.asarray(color, F).reshape(3, 1, 1)


def _pack(color: Array) -> Array:
    """0..1-Farben in 0xRRGGBB, grob gestuft, damit sich wenige Zellen ändern."""
    c = (np.clip(color, 0, 1) * 255).astype(np.int32) & 0xFC
    return c[0] << 16 | c[1] << 8 | c[2]


def _merge(color: Array, scale: float) -> Array:
    """Gleicht die Farbe benachbarter Zellen an, wenn sie sich ohnehin kaum unterscheiden.

    Die Windows-Konsole malt jeden Farbwechsel einzeln. Längere gleichfarbige Stücke
    machen sie um ein Vielfaches schneller; die Zeichen behalten die feine Struktur.
    """
    width = color.shape[2]
    for size, tolerance in MERGE:
        part = color[:, :, : width - width % size]
        groups = part.reshape(3, part.shape[1], -1, size)
        mean = groups.mean(3, keepdims=True)
        flat = np.abs(groups - mean).max((0, 3), keepdims=True) < tolerance * scale
        color[:, :, : part.shape[2]] = np.where(flat, mean, groups).reshape(part.shape)
    return color


class PondRasterizer:
    """Zeichnet einen Teich in fester Größe. Ufer und Grund werden vorberechnet."""

    DENSITY_WEIGHT = 7.0

    def __init__(self, width: int, height: int, charset: str = "ascii",
                 light: str = "abend", aspect: float = 2.0) -> None:
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            raise ValueError(f"Mindestgröße ist {MIN_WIDTH}x{MIN_HEIGHT} Zeichen")
        self.width, self.height, self.charset, self.aspect = width, height, charset, aspect
        self.w, self.h = width * SUB_X, height * SUB_Y
        self.sy = self.h / 2
        self.sx = self.sy * aspect * SUB_X / SUB_Y
        self.ratio = self.w / 2 / self.sx
        self.u = ((np.arange(self.w) + 0.5) / self.sx - self.ratio).astype(F)
        self.v = ((np.arange(self.h) + 0.5) / self.sy - 1).astype(F)[:, None]
        self._merging = 1.0  # wie großzügig ähnliche Farben zusammengelegt werden
        self._prepare_glyphs()
        self._prepare_ground()
        self.set_light(light)

    def set_light(self, name: str) -> None:
        self.light = LIGHTS[name]
        scene = _rgb(self.light.scene)
        self.ground = self.day_ground * scene
        self.shore = self.day_shore * scene * self.shore_alpha
        self.scene = scene
        # Zwischenspeicher: letzte Zellen, Fische, Lichtnetz und Seerosen
        self._last: tuple[Array, Array, Array | None] | None = None
        self._fish: dict[int, tuple | None] = {}
        self._tick = 0
        self._net: tuple[int, Array] | None = None
        self._pads: tuple[tuple, list] | None = None

    # --- Vorberechnung ----------------------------------------------------------

    def _prepare_glyphs(self) -> None:
        self.codes = np.array([ord(c) for c in GLYPH_SHAPES], np.int32)
        shapes = np.array(
            [[int(s[i:i + 2]) / 99 for i in range(0, 16, 2)] for s in GLYPH_SHAPES.values()], F
        )
        density = shapes.mean(1, keepdims=True)
        form = shapes - density
        density = density / density.max()
        self.glyphs = np.hstack([form, density * self.DENSITY_WEIGHT]).T
        self.glyph_bias = (0.35 * (form ** 2).sum(1)
                           + self.DENSITY_WEIGHT * density[:, 0] ** 2 / 2)
        # Striche und Klammern passen formal fast überall; ohne Abzug wirkt alles gestreift.
        self.glyph_bias[self.codes == ord("|")] += 0.35
        self.glyph_bias[np.isin(self.codes, [ord(c) for c in "[]{}"])] += 0.16
        rng = np.random.default_rng(5)
        self.grain = 0.55 * (rng.random((self.width * self.height, SUB_X * SUB_Y), F) - 0.5)

    def _stones(self, rng: np.random.Generator, points: Array) -> tuple[Array, Array, Array]:
        """Voronoi-Steine: Nummer, Abstand zur Fuge und Schattierung von links oben."""
        best = np.full((self.h, self.w), 9e9, F)
        second = best.copy()
        index = np.zeros((self.h, self.w), np.int32)
        for n, (x, y, size) in enumerate(points):
            d = np.sqrt((self.u - x) ** 2 + (self.v - y) ** 2) / size
            closer = d < best
            second = np.where(closer, best, np.minimum(second, d))
            best = np.where(closer, d, best)
            index[closer] = n
        side = -((self.u - points[index, 0]) * 0.6 + (self.v - points[index, 1]) * 0.8)
        return index, second - best, side / points[index, 2]

    def _prepare_ground(self) -> None:
        rng = np.random.default_rng(11)
        level = Shape(self.ratio).level(self.u, self.v)
        self.water = 1 - _step(level, 0.965, 0.985)
        deep = _step(level, 0.95, 0.25)

        # Grund: dunkles Blaugrün, zum Ufer hin heller, mit verschwommenen Kieseln.
        count = int(150 * self.ratio)
        pebbles = np.column_stack([rng.uniform(-self.ratio, self.ratio, count),
                                   rng.uniform(-1, 1, count), rng.uniform(0.7, 1.4, count)])
        index, gap, side = self._stones(rng, pebbles.astype(F))
        tone = rng.uniform(-1, 1, count).astype(F)[index]
        pebble = (0.35 * tone + 2.0 * side - 0.5 * (1 - _step(gap, 0, 0.03))) * (1 - 0.75 * deep)
        shallow, bottom = _rgb((0.100, 0.270, 0.235)), _rgb((0.018, 0.105, 0.135))
        ground = shallow + (bottom - shallow) * deep
        mud = smooth_noise(rng, self.h, self.w, self.sy * 0.3, self.sx * 0.3)
        ground = ground * (1 + 0.30 * pebble + 0.18 * mud)
        # Schatten der Ufersteine auf dem Wasser
        self.day_ground = (ground * (0.35 + 0.65 * _step(level, 0.99, 0.86))).astype(F)

        # Ufer: ein Ring aus Steinen, dahinter Moos, das ins Schwarze ausläuft.
        ring = []
        for scale, size, spread in ((1.045, 1.0, 0.02), (1.15, 0.85, 0.03), (1.26, 0.8, 0.04)):
            steps = int(22 * (1 + self.ratio) * 0.75)
            for k in range(steps):
                a = (k + rng.uniform(-0.25, 0.25)) / steps * math.tau
                x, y = math.cos(a) * self.ratio, math.sin(a)
                r = scale + rng.uniform(-spread, spread)
                r /= float(Shape(self.ratio).level(x, y))
                ring.append((x * r, y * r, size * rng.uniform(0.8, 1.25)))
        points = np.array(ring, F)
        index, gap, side = self._stones(rng, points)
        tone = rng.uniform(0.55, 1.1, len(points)).astype(F)[index]
        warm = rng.uniform(-1, 1, len(points)).astype(F)[index]
        fine = smooth_noise(rng, self.h, self.w, 3, 3)
        stone = np.stack([0.40 + 0.04 * warm, 0.40 + 0.01 * warm, 0.39 - 0.03 * warm])
        stone = stone * tone * (0.75 + 3.2 * side + 0.13 * fine) * (0.18 + 0.82 * _step(gap, 0.0, 0.045))
        moss = _rgb((0.09, 0.20, 0.06)) * (1 + 0.55 * fine + 0.4 * mud)
        grown = _step(level + 0.10 * mud, 1.08, 1.17)
        shore = stone + (moss - stone) * grown
        self.day_shore = np.clip(shore * (1 - 0.92 * _step(level, 1.02, 1.36)), 0, 1).astype(F)
        self.shore_alpha = (1 - self.water).astype(F)

    # --- Bild -------------------------------------------------------------------

    def picture(self, pond: Pond) -> Array:
        """Das Bild in Bildpunkten, vor der Umwandlung in Zeichen."""
        image = self.ground.copy()
        self._draw_caustics(image, pond.time)
        sprites = self._fish_sprites(pond)
        pads = self._pad_sprites(pond)
        # Alle Schatten liegen auf dem Grund, also unter allen Fischen.
        for depth, box, _, alpha in sprites:
            self._shadow(image, box, alpha, 0.05 + 0.10 * (1 - depth), 0.50)
        for box, _, alpha in pads:
            self._shadow(image, box, alpha, 0.13, 0.60)
        for depth, box, color, alpha in sprites:
            murk = 0.72 * depth  # tief schwimmende Fische versinken im Blaugrün
            area = image[(slice(None), *box)]
            color = color * (1 - murk) + _rgb((0.02, 0.13, 0.15)) * self.scene * murk
            area += (color - area) * alpha
        for food in pond.food:
            self._draw_food(image, food)
        for ring in pond.rings:
            self._draw_ring(image, ring)
        for box, color, alpha in pads:
            area = image[(slice(None), *box)]
            area += (color * self.scene - area) * alpha
        image *= self.water
        image += self.shore
        if self.light.fireflies:
            self._draw_fireflies(image, pond.time)
        return image

    def render(self, pond: Pond) -> CellFrame:
        return self._to_cells(self.picture(pond))

    def _box(self, x0: float, y0: float, x1: float, y1: float) -> tuple[slice, slice] | None:
        """Bildausschnitt in Bildpunkten zu Teichkoordinaten, None außerhalb."""
        left = max(0, int((x0 + self.ratio) * self.sx))
        right = min(self.w, int((x1 + self.ratio) * self.sx) + 2)
        top, bottom = max(0, int((y0 + 1) * self.sy)), min(self.h, int((y1 + 1) * self.sy) + 2)
        return (slice(top, bottom), slice(left, right)) if left < right and top < bottom else None

    def _shadow(self, image: Array, box: tuple[slice, slice], alpha: Array,
                offset: float, strength: float) -> None:
        dy, dx = int(offset * self.sy), int(offset * 0.7 * self.sx)
        rows, cols = box
        h, w = min(self.h - rows.start - dy, alpha.shape[0]), min(self.w - cols.start - dx, alpha.shape[1])
        if h > 0 and w > 0:
            top, left = rows.start + dy, cols.start + dx
            image[:, top:top + h, left:left + w] *= 1 - strength * alpha[:h, :w]

    def _draw_caustics(self, image: Array, time: float) -> None:
        """Wandernde Lichtnetze, in halber Auflösung und 12-mal pro Sekunde berechnet."""
        tick = int(time * 12)
        if self._net is None or self._net[0] != tick:
            self._net = tick, self._caustic_net(tick / 12)
        image += self._net[1]

    def _caustic_net(self, time: float) -> Array:
        x, y = self.u[::2] * 8.5, self.v[::2] * 8.5
        t = time * 0.45
        a = x + 0.9 * np.sin(y * 0.9 + t) + 0.5 * np.sin(y * 2.1 - 0.7 * t)
        b = y + 0.9 * np.sin(x * 0.8 - t) + 0.5 * np.sin(x * 1.9 + 0.8 * t)
        net = np.maximum(1 - np.abs(np.sin(a + 0.6 * np.sin(b))), 1 - np.abs(np.sin(b * 0.9 - 0.4 * t)))
        net = np.clip((net - 0.80) / 0.20, 0, 1) ** 2 * self.light.caustics
        net = net.repeat(2, 0).repeat(2, 1)[: self.h, : self.w]
        return net * _rgb((0.55, 1.0, 0.85)) * (0.35 + self.ground[1] * 2.2)

    # --- Fische -----------------------------------------------------------------

    def _bones(self, fish: Fish) -> Array:
        """Wirbelsäule samt Schwanzflosse mit der Schwimmwelle, von der Nase an."""
        kind = fish.species
        points = np.array(fish.spine, F)
        end = points[-1] - points[-3]
        reach = kind.tail * fish.length / TAIL_JOINTS / (np.hypot(*end) or 1)
        tail = points[-1] + end * reach * np.arange(1, TAIL_JOINTS + 1)[:, None]
        points = np.vstack([points, tail]).astype(F)
        s = np.concatenate([np.linspace(0, 1, JOINTS + 1),
                            1 + kind.tail * np.arange(1, TAIL_JOINTS + 1) / TAIL_JOINTS])
        along = np.empty_like(points)
        along[1:-1] = points[2:] - points[:-2]
        along[0], along[-1] = points[1] - points[0], points[-1] - points[-2]
        along /= np.maximum(np.hypot(along[:, :1], along[:, 1:]), 1e-6)
        power = min(1.4, 0.55 + 1.6 * fish.speed)
        wave = fish.length * power * (0.008 + 0.055 * s ** 2) * np.sin(fish.phase - 4.6 * s)
        return (points + np.column_stack([-along[:, 1], along[:, 0]]) * wave[:, None]).astype(F)

    def _fish_sprites(self, pond: Pond) -> list[tuple]:
        """Alle Fische von unten nach oben.

        Ruhige Fische schaffen pro Bild weniger als eine halbe Zelle. Sie werden deshalb
        abwechselnd nur in jedem zweiten Bild neu gezeichnet, schnelle immer.
        """
        self._tick += 1
        old, self._fish = self._fish, {}
        for n, fish in enumerate(pond.fish):
            sprite = old.get(id(fish))
            if sprite is None or fish.speed > CALM or (n + self._tick) % 2:
                sprite = self._fish_sprite(fish)
            self._fish[id(fish)] = sprite
        order = sorted(pond.fish, key=lambda fish: -fish.depth)
        return [(fish.depth, *sprite) for fish in order
                if (sprite := self._fish[id(fish)]) is not None]

    def _fish_sprite(self, fish: Fish) -> tuple[tuple[slice, slice], Array, Array] | None:
        kind, size = fish.species, fish.length
        bones = self._bones(fish)
        margin = size * (max(kind.girth + 0.75 * kind.pectoral, kind.tail_spread) + 0.02)
        box = self._box(*(bones.min(0) - margin), *(bones.max(0) + margin))
        if box is None:
            return None
        shape = box[0].stop - box[0].start, box[1].stop - box[1].start
        rows, cols, joint = self._near(bones, box, shape, self._reach(kind) * size)
        x, y = self.u[box[1]][cols], self.v[box[0], 0][rows]

        # Nächster Punkt auf der Wirbelsäule: Position s längs, d quer (in Fischlängen).
        # Nur die vier Glieder rund um das nächste Gelenk kommen dafür infrage.
        bone = np.diff(bones, axis=0)
        inverse = 1 / np.maximum((bone * bone).sum(1), 1e-9)
        near = np.clip(joint + np.arange(-2, 2)[:, None], 0, len(bone) - 1)
        bx, by = bone[:, 0][near], bone[:, 1][near]
        rx, ry = x - bones[:, 0][near], y - bones[:, 1][near]
        along = (rx * bx + ry * by) * inverse[near]
        t = np.clip(along, 0, 1)
        gap = (rx - bx * t) ** 2 + (ry - by * t) ** 2
        pick = gap.argmin(0), np.arange(len(x))
        n, t = near[pick], t[pick]
        behind = along[pick] > 1.001  # hinter der Schwanzspitze
        across = bx[pick] * ry[pick] - by[pick] * rx[pick]
        dist = np.sqrt(gap[pick]) / size
        d = np.where(across >= 0, dist, -dist)
        tail_step = kind.tail / TAIL_JOINTS
        at = n.astype(F) + t
        s = np.where(n < JOINTS, at / JOINTS, 1 + (at - JOINTS) * tail_step)
        soft = size * self.sy  # Bildpunkte pro Fischlänge, für weiche Kanten

        # Körper mit Haut, Wölbung und Glanzstreifen
        girth = PROFILE[(np.minimum(s, 1) * (len(PROFILE) - 1)).astype(np.int32)] * kind.girth
        body = np.clip((girth - dist) * soft + 0.5, 0, 1) * (s < 1)
        q = np.clip(d / np.maximum(girth, 1e-4), -1, 1)
        skin = fish.skin[:, np.minimum((s * SKIN_LENGTH).astype(np.int32), SKIN_LENGTH - 1),
                         ((q + 1) * 0.5 * (SKIN_WIDTH - 1) + 0.5).astype(np.int32)]
        unit = bone / np.maximum(np.hypot(bone[:, :1], bone[:, 1:]), 1e-6)
        facing = (unit[:, 1] * 0.6 - unit[:, 0] * 0.8)[n]  # Licht kommt von links oben
        round_ = np.sqrt(1 - q * q)
        shade = 0.40 + 0.62 * round_ + 0.20 * q * facing
        color = skin * shade
        if soft > 30:  # bei kleinen Fischen wären diese Einzelheiten nicht zu sehen
            gloss = 0.26 * np.exp(-(((q - 0.38 * np.sign(facing)) / 0.20) ** 2)) * (s > 0.05) * (s < 0.9)
            color += gloss * round_
            eye = ((s - 0.105) / 0.017) ** 2 + ((dist - 0.62 * kind.girth) / 0.017) ** 2 < 1
            color = np.where(eye, F(0.03), color)

        # Flossen: durchscheinend, mit Strahlen, unter dem Körper
        fan = np.clip((s - 0.96) / (kind.tail + 0.04), 0, 1)
        spread = 0.2 * kind.girth + (kind.tail_spread - 0.2 * kind.girth) * fan ** 0.8
        fork = 1 + kind.tail * (0.62 + 0.38 * np.minimum(1, dist / np.maximum(spread, 1e-4)))
        fins = (np.clip((spread - dist) * soft + 0.5, 0, 1) * np.clip((fork - s) * soft + 0.5, 0, 1)
                * (s > 0.96) * (0.80 - 0.32 * fan)
                * ~(behind & (n == len(bone) - 1)))
        rays = 0.80 + 0.28 * np.sin(np.arctan2(d, s - 0.86) * 34)
        if kind.pectoral:
            for root, scale in FINS:
                angle = 0.5 + 0.45 * scale + 0.22 * math.sin(fish.phase * 0.5 + root * 5)
                c, k = math.cos(angle), math.sin(angle)
                fx, fy = s - root, dist - 0.75 * kind.girth
                reach, thick = fx * c + fy * k, fy * c - fx * k
                long = kind.pectoral * scale
                oval = ((reach - long * 0.62) / (long * 0.66)) ** 2 + (thick / (long * 0.36)) ** 2
                fin = np.clip((1 - oval) * long * 0.3 * soft + 0.3, 0, 1) * 0.72
                rays = np.where(fin > fins, 0.80 + 0.28 * np.sin(np.arctan2(thick, reach + 0.03) * 14), rays)
                fins = np.maximum(fins, fin)
        fin_color = np.array(kind.fins, F)[:, None] * rays
        flat_alpha = body + fins * (1 - body)
        flat = fin_color + (color - fin_color) * body
        color, alpha = np.zeros((3, *shape), F), np.zeros(shape, F)
        color[:, rows, cols], alpha[rows, cols] = flat, flat_alpha
        if kind.barbels:
            self._draw_barbels(fish, bones, box, color, alpha)
        return box, color * _rgb(self.light.fish), alpha

    @staticmethod
    @lru_cache(maxsize=None)
    def _reach(kind: Species) -> Array:
        """Wie weit Körper und Flossen an jedem Gelenk seitlich reichen, in Fischlängen."""
        s = np.linspace(0, 1, JOINTS + 1)
        body = np.interp(s, np.linspace(0, 1, len(PROFILE)), PROFILE) * kind.girth
        for root, scale in FINS:
            beside = (s > root - 0.10) & (s < root + 0.12 + kind.pectoral * scale)
            body[beside] = np.maximum(body[beside], 0.75 * kind.girth + 1.1 * kind.pectoral * scale)
        fan = kind.tail_spread * np.linspace(0.4, 1, TAIL_JOINTS)
        return np.concatenate([body, fan]).astype(F)

    def _near(self, bones: Array, box: tuple[slice, slice], shape: tuple[int, int],
              reach: Array) -> tuple[Array, Array, Array]:
        """Bildpunkte in Reichweite des Fisches und ihr nächstes Gelenk.

        Gesucht wird grob in Blöcken zu 4 x 4 Bildpunkten.
        """
        x = self.u[box[1]][::4] + F(1.5 / self.sx)
        y = self.v[box[0], 0][::4] + F(1.5 / self.sy)
        gap = ((x[None, None, :] - bones[:, 0, None, None]) ** 2
               + (y[None, :, None] - bones[:, 1, None, None]) ** 2)
        step = max(np.hypot(*(bones[1] - bones[0])), np.hypot(*(bones[-1] - bones[-2]))) / 2
        reach = (reach + step + 2.2 / min(self.sx, self.sy)) ** 2
        near = (gap < reach[:, None, None]).any(0)
        near = near.repeat(4, 0).repeat(4, 1)[: shape[0], : shape[1]]
        rows, cols = np.nonzero(near)
        return rows, cols, gap.argmin(0)[rows // 4, cols // 4]

    def _draw_barbels(self, fish: Fish, bones: Array, box: tuple[slice, slice],
                      color: Array, alpha: Array) -> None:
        hx, hy = bones[0] - bones[1]
        norm = math.hypot(hx, hy) or 1
        hx, hy = hx / norm, hy / norm
        t = np.linspace(0, 1, 40)
        for side, spread in ((1, 0.10), (-1, 0.10), (1, 0.045), (-1, 0.045)):
            sway = 0.02 * math.sin(fish.phase * 0.6 + side)
            forward = fish.length * (0.10 * t - 0.03 * t * t - 0.02)
            out = fish.length * side * (0.03 + spread * t ** 1.4 + sway * t)
            px = bones[0][0] + hx * forward - hy * out
            py = bones[0][1] + hy * forward + hx * out
            c = ((px + self.ratio) * self.sx).astype(int) - box[1].start
            r = ((py + 1) * self.sy).astype(int) - box[0].start
            ok = (c >= 0) & (c < alpha.shape[1]) & (r >= 0) & (r < alpha.shape[0])
            r, c = r[ok], c[ok]
            alpha[r, c] = np.maximum(alpha[r, c], 0.8)
            color[:, r, c] = np.array((0.42, 0.38, 0.28), F)[:, None]

    # --- Oberfläche -------------------------------------------------------------

    def _draw_food(self, image: Array, food: Food) -> None:
        size = 0.016
        box = self._box(food.x - 0.04, food.y - 0.04, food.x + 0.04, food.y + 0.04)
        if box is None:
            return
        r = np.sqrt((self.u[box[1]] - food.x) ** 2 + (self.v[box[0]] - food.y) ** 2)
        alpha = np.clip((size - r) * self.sy + 0.7, 0, 1) * min(1.0, (FOOD_LIFE - food.age) / 3)
        area = image[(slice(None), *box)]
        area += (_rgb((0.95, 0.66, 0.30)) - area) * alpha

    def _draw_ring(self, image: Array, ring: Ring) -> None:
        radius = 0.02 + 0.17 * ring.age
        reach = radius + 0.05
        box = self._box(ring.x - reach, ring.y - reach, ring.x + reach, ring.y + reach)
        if box is None:
            return
        r = np.sqrt((self.u[box[1]] - ring.x) ** 2 + (self.v[box[0]] - ring.y) ** 2)
        fade = ring.strength * (1 - ring.age / RING_LIFE) ** 1.5
        wave = np.exp(-(((r - radius) / 0.013) ** 2)) + 0.5 * np.exp(-(((r - radius * 0.6) / 0.012) ** 2))
        trough = np.exp(-(((r - radius + 0.030) / 0.016) ** 2))
        area = image[(slice(None), *box)]
        area *= 1 - np.minimum(0.45 * fade * trough, 0.8)
        area += _rgb((0.50, 0.68, 0.70)) * (0.25 + 0.75 * self.scene) * (0.55 * fade * wave)

    def _pad_sprites(self, pond: Pond) -> list[tuple[tuple[slice, slice], Array, Array]]:
        """Die Blätter treiben so langsam, dass acht neue Bilder pro Sekunde genügen."""
        key = int(pond.time * 8), id(pond), pond.shape
        if self._pads is None or self._pads[0] != key:
            self._pads = key, [self._pad_sprite(pad, key[0] / 8) for pad in pond.pads]
        return self._pads[1]

    def _pad_sprite(self, pad: Pad, time: float) -> tuple[tuple[slice, slice], Array, Array]:
        x = pad.x + 0.010 * math.sin(time * 0.35 + pad.phase)
        y = pad.y + 0.008 * math.cos(time * 0.28 + pad.phase)
        turn = pad.angle + 0.06 * math.sin(time * 0.22 + pad.phase)
        size = pad.radius
        box = self._box(x - size * 1.05, y - size * 1.05, x + size * 1.05, y + size * 1.05)
        assert box is not None  # Seerosen liegen immer im Bild
        dx, dy = (self.u[box[1]] - x) / size, (self.v[box[0]] - y) / size
        r, angle = np.sqrt(dx * dx + dy * dy), np.arctan2(dy, dx) - turn
        edge = 0.96 + 0.025 * np.sin(angle * 7)
        alpha = np.clip((edge - r) * size * self.sy + 0.5, 0, 1)
        away = np.abs((angle + math.pi) % math.tau - math.pi)
        alpha = alpha * np.clip((away - 0.20) * r * size * self.sy + 0.5, 0, 1)  # Kerbe
        veins = np.exp(-((np.sin(angle * 6.5) / 0.20) ** 2)) * _step(r, 0.05, 0.35)
        light = 0.72 + 0.26 * r - 0.16 * (dx * 0.6 + dy * 0.8) + 0.30 * veins
        color = _rgb((0.17, 0.46, 0.15)) * light
        color = color + (_rgb((0.42, 0.50, 0.18)) - color) * _step(r, 0.86, 0.96) * 0.8
        if pad.flower:
            color, alpha = self._bloom(color, alpha, dx, dy, turn)
        return box, color, alpha

    @staticmethod
    def _bloom(color: Array, alpha: Array, dx: Array, dy: Array, turn: float) -> tuple[Array, Array]:
        """Lotusblüte aus drei Lagen spitzer Blätter mit gelber Mitte."""
        dx, dy = (dx + 0.08) / 0.66, (dy + 0.05) / 0.66
        r, angle = np.sqrt(dx * dx + dy * dy), np.arctan2(dy, dx) + turn
        for size, shift, tone in ((1.0, 0.0, 0.80), (0.74, 0.39, 0.93), (0.48, 0.1, 1.05)):
            leaf = np.abs(np.cos(4 * (angle - shift)))
            petal = np.clip((size * (0.42 + 0.58 * leaf ** 0.7) - r) * 14, 0, 1)
            tint = _rgb((1.0, 0.86, 0.90)) + (_rgb((1.0, 0.36, 0.62)) - _rgb((1.0, 0.86, 0.90))) * np.clip(r / size, 0, 1)
            tint = tint * tone * (0.62 + 0.38 * leaf)
            color = color + (tint - color) * petal
            alpha = np.maximum(alpha, petal)
        color = color + (_rgb((1.0, 0.80, 0.20)) - color) * np.clip((0.17 - r) * 14, 0, 1)
        return color, alpha

    def _draw_fireflies(self, image: Array, time: float) -> None:
        for n in range(9):
            x = self.ratio * 0.92 * math.sin(time * (0.050 + 0.007 * n) + n * 2.4)
            y = 0.90 * math.sin(time * (0.067 + 0.006 * n) + n * 1.7)
            glow = max(0.0, math.sin(time * (0.8 + 0.09 * n) + n * 1.9)) ** 2 * self.light.fireflies
            box = self._box(x - 0.09, y - 0.09, x + 0.09, y + 0.09)
            if box is None or glow < 0.02:
                continue
            d = ((self.u[box[1]] - x) ** 2 + (self.v[box[0]] - y) ** 2)
            spot = np.exp(-d / 0.0002) + 0.22 * np.exp(-d / 0.0016)
            image[(slice(None), *box)] += _rgb((0.85, 1.0, 0.30)) * (glow * spot)

    # --- Bildpunkte -> Zeichen --------------------------------------------------

    def _to_cells(self, image: Array) -> CellFrame:
        h, w = self.height, self.width
        if self.charset == "blocks":
            halves = image.reshape(3, h, 2, 2, w, SUB_X).mean((3, 5))
            fg, bg = self._steady(halves[:, :, 0], halves[:, :, 1], None)
            fg, bg = _pack(fg), _pack(bg)
            chars = np.where(fg == bg, 32, ord("▀")).astype(np.int32)
            return CellFrame(chars, np.where(fg == bg, 0, fg), bg)
        color = image.reshape(3, h, SUB_Y, w, SUB_X).mean((2, 4))
        light = image[0] * 0.34 + image[1] * 0.50 + image[2] * 0.16
        light = light.reshape(h, SUB_Y, w, SUB_X).transpose(0, 2, 1, 3).reshape(h * w, -1)
        mean = light.mean(1, keepdims=True)
        # Ortsfestes Korn gibt glatten Flächen Struktur, ohne zu flimmern.
        form = (light - mean) * 2.4 + self.grain * (0.08 + mean)
        score = np.hstack([form, np.clip(1.15 * mean ** 0.75, 0, 1)]) @ self.glyphs - self.glyph_bias
        best = score.argmax(1)
        if self._last is not None:
            # Ein Zeichen bleibt stehen, bis ein anderes deutlich besser passt.
            cells, old = np.arange(h * w), self._last[2]
            best = np.where(score[cells, old] > score[cells, best] - KEEP_GLYPH, old, best)
        color, _ = self._steady(color, color, best)
        color = _merge(color.copy(), self._merging)
        level = color[0] * 0.34 + color[1] * 0.50 + color[2] * 0.16
        # Schrift heller als die Fläche dahinter, zusammen ergibt das wieder die Farbe.
        ink = color * np.minimum(2.0, 1 / np.maximum(color.max(0), 0.05))
        fg = _pack(ink * (0.55 + 0.45 * _step(level, 0.0, 0.40)))
        bg = _pack(color * (0.58 + 0.10 * _step(level, 0.1, 0.4)))
        chars = np.where(level < 0.012, 32, self.codes[best].reshape(h, w))
        self._tune_merging(fg, bg)
        return CellFrame(chars, np.where(chars == 32, 0, fg), bg)

    def _tune_merging(self, fg: Array, bg: Array) -> None:
        """Hält die Zahl der Farbwechsel im Rahmen, egal wie hell oder voll der Teich ist."""
        runs = np.count_nonzero((fg[:, 1:] != fg[:, :-1]) | (bg[:, 1:] != bg[:, :-1])) / fg.size
        if runs > MAX_RUNS * 1.05:
            self._merging = min(4.0, self._merging * 1.08)
        elif runs < MAX_RUNS * 0.75:
            self._merging = max(0.5, self._merging / 1.04)

    def _steady(self, first: Array, second: Array, glyphs: Array | None) -> tuple[Array, Array]:
        """Übernimmt alte Farben, solange sich eine Zelle kaum ändert (weniger Ausgabe)."""
        if self._last is not None:
            a, b, _ = self._last
            change = np.maximum(np.abs(first - a).max(0), np.abs(second - b).max(0))
            keep = change < KEEP_COLOR
            first, second = np.where(keep, a, first), np.where(keep, b, second)
        self._last = first, second, glyphs
        return first, second

