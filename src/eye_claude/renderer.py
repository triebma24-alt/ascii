"""Render-Logik: Rig + Pose -> Bildpunkte -> passende ASCII-Zeichen -> Terminal.

Jede Terminalzelle wird mit 2 x 4 Bildpunkten berechnet. Danach wird das Zeichen
gewählt, dessen Dichte und Form diesen acht Helligkeiten am nächsten kommen.
Kanten, Haare und Fasern bleiben so schärfer als mit einer reinen Helligkeitsrampe.

Farbbilder haben die Form [Kanal, y, x]; so rechnet numpy deutlich schneller.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from eye_anim.renderer import TerminalRenderer
from eye_anim.states import Pose
from eye_claude.layers import IRIS_COLORS, VIEW, Array, DetailRig, Hairs
from eye_claude.motifs import MOTIFS, Disc
from eye_claude.shapes import GLYPH_SHAPES

MIN_WIDTH, MIN_HEIGHT = 40, 14
SUB_X, SUB_Y = 2, 4
STAR_GLYPHS = "@%#&8B$MWQ0OZ*XCY1+"  # Zeichen, die im Stern um die Mitte kreisen
CHARSETS = ("ascii", "blocks")
IRISES = (*IRIS_COLORS, *MOTIFS)
F = np.float32


@dataclass
class CellFrame:
    """Backbuffer: Zeichencodes sowie Vorder- und Hintergrundfarbe (0xRRGGBB)."""

    chars: Array
    fg: Array
    bg: Array

    @classmethod
    def blank(cls, width: int, height: int) -> "CellFrame":
        shape = (height, width)
        return cls(np.full(shape, 32, np.int32), np.zeros(shape, np.int32),
                   np.zeros(shape, np.int32))

    @property
    def width(self) -> int:
        return self.chars.shape[1]

    @property
    def height(self) -> int:
        return self.chars.shape[0]

    def text(self, x: int, y: int, text: str, color: int = 0x5C5C5C) -> None:
        text = text[: max(0, self.width - x)]
        if text and 0 <= y < self.height:
            self.chars[y, x:x + len(text)] = [ord(c) for c in text]
            self.fg[y, x:x + len(text)] = color
            self.bg[y, x:x + len(text)] = 0

    def lines(self) -> list[str]:
        return ["".join(map(chr, row)) for row in self.chars.tolist()]


def _gauss(d: Array, width: float) -> Array:
    return np.exp(-((d / width) ** 2))


def _step(x: Array, low: float, high: float) -> Array:
    t = np.clip((x - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def _rgb(color: object) -> Array:
    return np.asarray(color, F).reshape(3, 1, 1)


def _blend(image: Array, color: object, alpha: Array) -> None:
    image += (_rgb(color) - image) * alpha


def _smooth_noise(rng: np.random.Generator, h: int, w: int, step: float) -> Array:
    gy, gx = int(h / step) + 3, int(w / step) + 3
    grid = rng.random((gy, gx)).astype(F) - 0.5
    y, x = np.arange(h) / step, np.arange(w) / step
    i, j = y.astype(int), x.astype(int)
    ty, tx = (y - i)[:, None].astype(F), (x - j)[None, :].astype(F)
    a = grid[i][:, j] * (1 - tx) + grid[i][:, j + 1] * tx
    b = grid[i + 1][:, j] * (1 - tx) + grid[i + 1][:, j + 1] * tx
    return a * (1 - ty) + b * ty


class DetailRasterizer:
    """Zeichnet das Rig in einer Pose. Größenabhängiges wird vorberechnet."""

    DENSITY_WEIGHT = 7.0

    def __init__(
        self, rig: DetailRig, width: int, height: int, charset: str = "ascii",
        iris: str = "blau", aspect: float = 2.0,
    ) -> None:
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            raise ValueError(f"Mindestgröße ist {MIN_WIDTH}x{MIN_HEIGHT} Zeichen")
        self.rig, self.width, self.height = rig, width, height
        self.charset, self.aspect = charset, aspect
        self.set_iris(iris)

        left, top, right, bottom = VIEW
        cell = min(width / (right - left), height * aspect / (bottom - top))
        self.sx, self.sy = cell * SUB_X, cell / aspect * SUB_Y
        self.w, self.h = width * SUB_X, height * SUB_Y
        self.ox = self.w / 2 - (left + right) / 2 * self.sx
        self.oy = self.h / 2 - (top + bottom) / 2 * self.sy
        self.u = ((np.arange(self.w) + 0.5 - self.ox) / self.sx).astype(F)
        self.v = ((np.arange(self.h) + 0.5 - self.oy) / self.sy).astype(F)[:, None]

        def sample(curve) -> Array:
            return np.array([curve(float(x)) for x in self.u], F)

        lid = rig.lid
        self.upper, self.lower = sample(lid.upper), sample(lid.lower)
        self.crease, self.bag = sample(lid.crease), sample(lid.bag)
        self.inside = (self.u > lid.inner_x) & (self.u < lid.outer_x)
        self.hair_edges = {
            id(h): (np.array([lid.upper(x) for x in h.x]), np.array([lid.lower(x) for x in h.x]))
            for h in (rig.upper_lashes, rig.lower_lashes)
        }
        self.brow_y = np.array([rig.brow_curve(x) for x in rig.brow.x]) + rig.brow.offset
        self.hair_color = _rgb(rig.colors.hair) * rig.lighting.hair
        self._prepare_skin()
        self._prepare_glyphs()
        self._brow_cache: tuple[int, tuple] | None = None
        self._skin_key: tuple | None = None

    def set_iris(self, name: str) -> None:
        """Wechselt Irisfarbe oder Motiv, ohne etwas neu zu berechnen."""
        self.motif = MOTIFS.get(name)
        if self.motif is None:
            self.iris_colors = [_rgb(c) for c in IRIS_COLORS[name]]

    # --- Vorberechnung ------------------------------------------------------

    def _prepare_skin(self) -> None:
        u, v = self.u[None, :], self.v
        rng = np.random.default_rng(5)
        light = np.full((self.h, self.w), 0.60, F)
        light += 0.17 * np.exp(-((u - 0.45) ** 2) / 0.35 - ((v + 0.74) ** 2) / 0.014)
        light += 0.13 * np.exp(-((u - 0.25) ** 2) / 0.4 - ((v - 0.66) ** 2) / 0.03)
        light += 0.10 * np.exp(-((u + 1.2) ** 2) / 0.02)  # Nasenrücken
        light -= 0.24 * np.exp(-((u + 0.97) ** 2) / 0.05 - ((v + 0.28) ** 2) / 0.10)
        light -= 0.08 * _step(u, 0.9, 1.4)
        scale = self.sx / 145  # Poren behalten unabhängig von der Größe ihre Körnung
        light += 0.10 * _smooth_noise(rng, self.h, self.w, max(2.0, 26 * scale))
        light += 0.07 * _smooth_noise(rng, self.h, self.w, max(1.5, 6 * scale))
        light += 0.07 * (rng.random((self.h, self.w), F) - 0.5)
        for curve, depth in self.rig.folds:
            points = curve.points
            y = np.array([curve(float(x)) for x in self.u], F)
            ends = _step(self.u, points[0][0], points[0][0] + 0.12)
            ends = ends * (1 - _step(self.u, points[-1][0] - 0.12, points[-1][0]))
            d = v - y
            light += depth * ends * (0.6 * _gauss(d - 0.022, 0.014) - _gauss(d, 0.011))
        colors = self.rig.colors
        flush = 0.55 * np.exp(-((u + 0.95) ** 2) / 0.06 - ((v - 0.12) ** 2) / 0.05)
        flush = flush + 0.28 * _gauss(v - self.lower - 0.05, 0.09) * self.inside
        self.skin_tint = np.empty((3, self.h, self.w), F)
        self.skin_tint[:] = _rgb(colors.skin)
        _blend(self.skin_tint, colors.flush, np.clip(flush, 0, 1))
        self.skin_light = light
        # Lichtschein ums Auge: Die Haut läuft ohne sichtbare Kante ins Schwarze aus.
        scene = self.rig.lighting
        distance = (u / scene.reach[0]) ** 2 + ((v + 0.06) / scene.reach[1]) ** 2
        border = _step(1.36 - np.abs(u), 0.0, 0.35)
        border = border * _step(v, -1.15, -0.85) * (1 - _step(v, 0.45, 0.72))
        # In der Mitte gedeckelt, sonst blitzt das helle Lid beim Blinzeln auf.
        distance = np.maximum(distance, 0.9)
        self.skin_glow = scene.skin * np.exp(-0.75 * distance) * border
        gray = self.skin_tint.mean(0, keepdims=True)
        self.skin_tint = gray + (self.skin_tint - gray) * scene.skin_color

    def _prepare_glyphs(self) -> None:
        self.codes = np.array([ord(c) for c in GLYPH_SHAPES], np.int32)
        shapes = np.array(
            [[int(s[i:i + 2]) / 99 for i in range(0, 16, 2)] for s in GLYPH_SHAPES.values()], F
        )
        # Dichte und Form getrennt gewichten. Gesucht ist das Zeichen mit dem kleinsten
        # Abstand; ausmultipliziert genügt dafür eine einzige Matrixmultiplikation.
        density = shapes.mean(1, keepdims=True)
        form = shapes - density
        density = density / density.max()
        weight = self.DENSITY_WEIGHT
        self.glyphs = np.hstack([form, density * weight]).T
        self.glyph_bias = 0.35 * (form ** 2).sum(1) + weight * density[:, 0] ** 2 / 2
        # Senkrechte Striche passen formal fast überall; ohne Abzug wirkt Haut gestreift.
        self.glyph_bias[self.codes == ord("|")] += 0.35
        rng = np.random.default_rng(3)
        self.star_codes = np.array([ord(c) for c in STAR_GLYPHS], np.int32)
        self.star_random = rng.random((64, 512), F)
        self.grain = 0.7 * (rng.random((self.height, self.width, SUB_X * SUB_Y), F) - 0.5)

    # --- Bildaufbau -----------------------------------------------------------

    def render(self, pose: Pose, spin: float = 0.0, time: float = 0.0) -> CellFrame:
        """Zeichnet ein Bild.

        `spin` dreht die Zeichen im Stern (Bogenmaß), `time` bewegt das Iris-Motiv
        (Sekunden).
        """
        up, low = self._lid_edges(self.upper, self.lower, pose)
        # Haut und Haare hängen nur von Lid und Braue ab: sonst aus dem Cache.
        key = tuple(round(x * 250) for x in (pose.upper_lid, pose.lower_lid, pose.brow, pose.bag))
        if key != self._skin_key:
            self._skin_key = key
            self._skin = self._draw_skin(pose, up, low)
            self._lash_mask = self._lash_layer(pose)
            self._box = self._eye_box(up, low)
            full = self._skin.copy()
            self._finish(full, (slice(0, self.h), slice(0, self.w)))
            self._skin_cells = self._to_cells(full)

        # Pro Bild wird nur der Ausschnitt mit dem Augapfel neu berechnet.
        rows, cols = self._box
        part = self._skin[:, rows, cols].copy()
        star = self._draw_eyeball(
            part, pose, up[None, cols], low[None, cols], spin, time
        )
        self._finish(part, self._box)
        r0, c0 = rows.start // SUB_Y, cols.start // SUB_X
        cells = self._to_cells(part, r0, c0)
        if self.charset == "ascii":
            self._spin_star(cells, pose, star * (1 - self._lash_mask[0][self._box]), spin)
        old = self._skin_cells
        frame = CellFrame(old.chars.copy(), old.fg.copy(), old.bg.copy())
        area = slice(r0, r0 + cells.height), slice(c0, c0 + cells.width)
        frame.chars[area], frame.fg[area], frame.bg[area] = cells.chars, cells.fg, cells.bg
        return frame

    def _eye_box(self, up: Array, low: Array) -> tuple[slice, slice]:
        """Ausschnitt um die Lidspalte, auf ganze Zellen gerundet."""
        cols = np.flatnonzero(self.inside)
        c0 = cols[0] // SUB_X * SUB_X
        c1 = min(self.w, (cols[-1] // SUB_X + 1) * SUB_X)
        top = int(up[cols].min() * self.sy + self.oy) - 4
        bottom = int(low[cols].max() * self.sy + self.oy) + 11
        r0 = max(0, top // SUB_Y * SUB_Y)
        r1 = min(self.h, (bottom // SUB_Y + 1) * SUB_Y)
        return slice(int(r0), int(r1)), slice(int(c0), int(c1))

    def _finish(self, image: Array, box: tuple[slice, slice]) -> None:
        """Wimpern über alles legen."""
        alpha, tone = self._lash_mask
        used = np.flatnonzero(alpha[box].any(1))
        if len(used):
            rows = slice(used[0], used[-1] + 1)
            alpha, tone = alpha[box][rows], tone[box][rows]
            _blend_to(image[:, rows], self.hair_color * tone, alpha)

    def _lid_edges(self, upper: Array, lower: Array, pose: Pose) -> tuple[Array, Array]:
        meet = upper + (lower - upper) * self.rig.lid.meet
        return upper + (meet - upper) * pose.upper_lid, lower + (meet - lower) * pose.lower_lid

    def _draw_skin(self, pose: Pose, up: Array, low: Array) -> Array:
        v, inside = self.v, self.inside
        closed = min(1.0, max(0.0, pose.upper_lid))
        light = self.skin_light.copy()
        crease = self.crease + np.where(inside, (up - self.upper) * 0.12, 0)
        reach = _step(self.u, -1.04, -0.8) * (1 - _step(self.u, 1.0, 1.2))

        d = v - crease
        light -= (0.36 - 0.16 * closed) * reach * _gauss(d, 0.028)
        light += 0.09 * reach * _gauss(d + 0.07, 0.05)
        # Bewegliches Oberlid: gewölbt, mit weichem Glanz auf der höchsten Stelle.
        span = np.maximum(0.04, up - crease)
        t = np.clip(d / span, 0, 1)
        on_lid = inside * reach * (d > 0) * (v < up)
        light += on_lid * (0.20 * np.sin(np.pi * t * 0.92) - 0.05)
        light += on_lid * 0.10 * _gauss(t - 0.55, 0.16) * np.exp(-((self.u - 0.05) ** 2) / 0.12)

        d = v - self.bag
        light -= (0.05 + 0.22 * pose.bag) * reach * _gauss(d, 0.032)
        t = np.clip((v - low) / np.maximum(0.05, self.bag - low), 0, 1)
        below = inside * reach * (v > low)
        light += below * (0.04 + 0.12 * pose.bag) * np.sin(np.pi * t)
        light -= 0.10 * below * _gauss(v - low - 0.055, 0.02)

        image = self.skin_tint * np.clip(light, 0.05, 1.1)
        self._draw_brow(image, pose)
        image *= self.skin_glow
        return image

    def _spin_star(self, cells: CellFrame, pose: Pose, star: Array, spin: float) -> None:
        """Lässt die Zeichen im Stern um dessen Mitte kreisen; die Form bleibt stehen.

        Die Zeichen sitzen auf Ringen. Jeder Ring ist in Plätze geteilt, die sich mit
        `spin` weiterdrehen; die Zelle zeigt das Zeichen, das gerade über ihr liegt.
        """
        cover = star.reshape(cells.height, SUB_Y, cells.width, SUB_X).mean((1, 3))
        y, x = np.nonzero(cover > 0.42)
        if not len(y):
            return
        rows, cols = self._box
        cx, cy = self._iris_center(pose)
        dx = (cols.start + (x + 0.5) * SUB_X - self.ox) / self.sx - cx
        dy = (rows.start + (y + 0.5) * SUB_Y - self.oy) / self.sy - cy
        step = SUB_Y / self.sy  # Ringbreite: eine Zeilenhöhe
        ring = (np.hypot(dx, dy) / step).astype(int)
        slots = np.maximum(3, np.round(2 * np.pi * (ring + 0.5) * self.aspect / 1.5)).astype(int)
        turn = (np.arctan2(dy, dx) - spin) / (2 * np.pi)
        slot = np.floor(turn * slots).astype(int) % slots
        pick = self.star_random[ring % 64, slot % 512]
        cells.chars[y, x] = self.star_codes[(pick * len(self.star_codes)).astype(int)]
        # Jedes Zeichen nimmt seine eigene Helligkeit mit: so ist die Drehung gut sichtbar.
        glow = 0.62 + 0.5 * (pick * 7 % 1)
        ink = cells.fg[y, x]
        rgb = np.stack([ink >> 16, ink >> 8 & 255, ink & 255]) / 255 * glow
        cells.fg[y, x] = _pack(rgb)

    def _iris_center(self, pose: Pose) -> tuple[float, float]:
        rig = self.rig
        return (rig.iris_center[0] + pose.gaze_x * rig.travel[0],
                rig.iris_center[1] + pose.gaze_y * rig.travel[1])

    def _draw_eyeball(
        self, box: Array, pose: Pose, up: Array, low: Array, spin: float, time: float
    ) -> Array:
        """Malt den Augapfel in `box` und liefert die sichtbare Deckung des Sterns."""
        rig, colors = self.rig, self.rig.colors
        rows, cols = self._box
        u, v = self.u[None, cols], self.v[rows]
        px = 1 / self.sy

        gx, gy = pose.gaze_x, pose.gaze_y
        cx, cy = self._iris_center(pose)
        dx = (u - cx) / (1 - 0.13 * gx * gx)
        dy = (v - cy) / (1 - 0.08 * gy * gy)

        # Lederhaut: Kugel mit Äderchen, die sich mit dem Blick bewegen.
        light = 0.97 - 0.40 * u * u - 0.22 * _step(v - low, -0.16, 0.03)
        ball = np.empty(box.shape, F)
        ball[:] = _rgb(colors.sclera)
        th, tw = rig.veins.shape
        ti = np.clip(((v - gy * rig.travel[1]) / 1.05 + 0.5) * th, 0, th - 1).astype(int)
        tj = np.clip(((u - gx * rig.travel[0]) / 3.2 + 0.5) * tw, 0, tw - 1).astype(int)
        _blend(ball, colors.vein, 0.95 * rig.veins[ti, tj] * _step(np.abs(u), 0.35, 0.75))
        _blend(ball, colors.flush, 0.30 * _step(np.abs(u), 0.70, 1.0))

        # Tränenkarunkel mit feuchten Glanzpunkten.
        bump = 0.5 + 0.5 * np.sin(u * 95) * np.sin(v * 80)
        end = -0.83 + 0.03 * np.sin(v * 24)
        _blend(ball, colors.caruncle, 1 - _step(u - end, -0.02, 0.05))
        light = light + (u < end) * (0.10 + 0.22 * bump)
        # Schlagschatten von Oberlid und Wimpern. Die Iris bekommt davon nur wenig ab,
        # damit ihre Farbe voll erhalten bleibt.
        depth = v - up
        shade = _step(depth + 0.05 * np.sin(u * 70 + 2 * np.sin(u * 23)), -0.02, 0.20)
        ball *= light * (0.34 + 0.66 * shade) * rig.lighting.sclera

        # Iris und Reflexe liegen in einem kleinen Teilbild: nur dort rechnen.
        reach = rig.iris_radius * 1.2
        near = (
            slice(*np.searchsorted(v[:, 0], (cy - reach, cy + reach))),
            slice(*np.searchsorted(u[0], (cx - reach, cx + reach))),
        )
        dx, dy = dx[:, near[1]], dy[near[0]]
        r = np.sqrt(dx * dx + dy * dy) / rig.iris_radius
        star = np.zeros(box.shape[1:], F)
        star[near] = self._draw_iris(
            ball[:, near[0], near[1]], dx, dy, r, shade[near], pose, spin, time
        )
        star[near] *= 1 - self._draw_reflections(
            ball[:, near[0], near[1]], u[:, near[1]], v[near[0]], pose
        )
        film = _gauss(v - low + 0.018, 0.010) * (0.35 + 0.65 * (np.sin(u * 31) > 0.2))
        _blend(ball, (0.62, 0.66, 0.72), 0.45 * film * _step(low - up, 0.05, 0.15))

        visible = _step(depth, 0.0, 1.5 * px) * _step(low - v, 0.0, 1.5 * px)
        _blend_to(box, ball, visible)

        # Wasserlinie: feuchter Rand des Unterlids. Darüber der dunkle Wimpernkranz.
        rim = _step(v - low, -px, px) * (1 - _step(v - low, 0.026, 0.044))
        rim = rim * _step(u, -1.0, -0.86) * (1 - _step(u, 0.9, 1.0))
        rim = rim * (1 - 0.6 * min(1.0, max(0.0, pose.upper_lid)))
        _blend(box, _rgb(colors.waterline) * rig.lighting.waterline, 0.85 * rim)
        liner = _gauss(depth + 0.004, 0.017) * _step(u, -0.95, -0.6)
        _blend(box, self.hair_color, 0.92 * liner)
        return star * visible * (1 - liner)

    def _draw_iris(
        self, ball: Array, dx: Array, dy: Array, r: Array, shade: Array, pose: Pose,
        spin: float, time: float,
    ) -> Array:
        """Malt Iris und Pupille und liefert die Maske des Sterns."""
        rig, colors = self.rig, self.rig.colors
        _blend(ball, colors.limbus, 0.55 * _gauss(r - 1.0, 0.075))
        size = rig.star_size[0] + (rig.star_size[1] - rig.star_size[0]) * pose.pupil
        angle = np.arctan2(dy, dx)
        if self.motif is None:
            iris = self._fibre_iris(dx, dy, r, angle, size * 1.06, shade)
        else:
            size *= self.motif.star
            scale = 1 / rig.iris_radius
            iris = self.motif.paint(Disc(
                dx * scale, dy * scale, r, angle, time, pose.pupil, size * 1.06,
                soft=1.2 * scale / self.sy,
            ))
            iris = np.clip(iris, 0, 1.15) * (1 - 0.72 * _step(r, 0.92, 1.0))
            iris = iris * (0.72 + 0.28 * shade)
        _blend_to(ball, iris, 1 - _step(r, 0.965, 1.02))
        if not size:
            return np.zeros_like(r)
        return self._draw_star(ball, dx, dy, r, angle, size, spin)

    def _fibre_iris(
        self, dx: Array, dy: Array, r: Array, angle: Array, hole: float, shade: Array
    ) -> Array:
        """Natürliche Iris aus Fasern, Krause und dunklem Außenring."""
        rig = self.rig
        t = np.clip((r - hole) / (1 - hole), 0, 1)
        nr, na = rig.iris_light.shape
        ti = (t * (nr - 1)).astype(int)
        tj = ((angle / (2 * np.pi) + 0.5) * na).astype(int) % na
        outer, middle, inner = self.iris_colors
        tint = middle + (outer - middle) * _step(t, 0.45, 1.0)
        tint += (inner - tint) * rig.iris_warm[ti, tj]
        light = rig.iris_light[ti, tj] * rig.lighting.iris * (0.72 + 0.28 * shade)
        # Licht fällt von links oben ein und sammelt sich gegenüber.
        light = light * (1.0 + 0.40 * (dx * 0.5 + dy) / rig.iris_radius)
        light = light * (1 - 0.72 * _step(r, 0.86, 1.0)) * (0.45 + 0.55 * _step(t, 0.0, 0.12))
        return tint * light

    def _draw_star(
        self, ball: Array, dx: Array, dy: Array, r: Array, angle: Array, size: float, spin: float
    ) -> Array:
        """Die Pupille: Claude-Stern in Koralle, dunkel hinterlegt."""
        rig, colors = self.rig, self.rig.colors
        hole = size * 1.06
        _blend(ball, colors.pupil, 1 - _step(r, hole - 0.05, hole + 0.02))
        n = rig.star.shape[0]
        scale = n / 2 / (size * rig.iris_radius)
        si, sj = (dy * scale + n / 2).astype(int), (dx * scale + n / 2).astype(int)
        valid = (si >= 0) & (si < n) & (sj >= 0) & (sj < n)
        mask = rig.star[si.clip(0, n - 1), sj.clip(0, n - 1)] * valid
        glow = np.clip(1 - r / size, 0, 1)
        star = _rgb(colors.star) * 1.2
        star = star + (_rgb(colors.star_core) - star) * glow * 0.8
        gray = star.mean(0, keepdims=True)
        star = gray + (star - gray) * rig.lighting.star_color
        # Ein sanfter Lichtwirbel dreht sich mit den Zeichen.
        star *= 0.88 + 0.16 * np.sin(3 * (angle - spin) + 5 * r)
        _blend_to(ball, star, mask)
        return mask

    def _draw_reflections(self, ball: Array, u: Array, v: Array, pose: Pose) -> Array:
        """Malt die Hornhautreflexe und liefert, wie stark sie das Auge verdecken."""
        rig = self.rig
        # Hornhautreflexe folgen dem Blick schwächer und rutschen beim Lidschluss.
        x = u - rig.iris_center[0] - pose.gaze_x * rig.travel[0] * 0.8 - pose.glint_x
        y = v - rig.iris_center[1] - pose.gaze_y * rig.travel[1] * 0.8 - pose.glint_y
        px = 1.2 / self.sy

        def pane(cx: float, cy: float, hw: float, hh: float) -> Array:
            px_, py = x - cx, y - cy - 0.9 * (x - cx) ** 2  # an der Wölbung gebogen
            return (1 - _step(np.abs(px_), hw - px, hw + px)) * (
                1 - _step(np.abs(py), hh - px, hh + px)
            )

        # Über Motiven bleibt der Fensterreflex klein und zart, damit man sie gut sieht.
        size, strength = (1.0, 1.0) if self.motif is None else (0.62, 0.55)
        window = strength * pane(-0.225, -0.165, 0.075 * size, 0.068 * size)
        bars = np.maximum(_gauss(x + 0.225, 0.009), _gauss(y + 0.165, 0.009)) * (size == 1)
        _blend(ball, (1.0, 1.0, 1.0), window * (1 - 0.6 * bars))
        _blend(ball, (0.86, 0.94, 1.0), 0.75 * strength * pane(0.255, 0.165, 0.030, 0.026))
        # Schwacher Bogen: Spiegelung der Umgebung am unteren Hornhautrand.
        r = np.sqrt(x * x + y * y) / rig.iris_radius
        _blend(ball, (0.80, 0.90, 1.0), 0.20 * _gauss(r - 0.86, 0.045) * _step(y, 0.12, 0.3))
        return window

    # --- Haare ----------------------------------------------------------------

    def _trace(
        self, x: Array, y: Array, hairs: Hairs, dy: Array
    ) -> tuple[Array, Array, Array, Array]:
        """Tastet alle Haare gleichzeitig ab: Zeile, Spalte, Deckkraft, Ton."""
        longest = float(np.max(np.hypot((hairs.dx + hairs.bend) * self.sx, dy * self.sy)))
        t = np.linspace(0, 1, max(6, int(longest * 1.4)), dtype=F)[None, :, None]
        thick = max(1, int(np.ceil(hairs.width.max() * self.sx * 2)))
        side = np.linspace(-0.5, 0.5, thick, dtype=F)[None, None, :] if thick > 1 else np.zeros((1, 1, 1), F)

        def col(a: Array) -> Array:
            return a[:, None, None]

        taper = 1 - t ** 1.5
        px = col(x) + col(hairs.dx) * t + col(hairs.bend) * t * t
        px = px + side * col(hairs.width) * 2 * taper
        py = np.broadcast_to(col(y) + col(dy) * t, px.shape)
        c = np.floor(px * self.sx + self.ox).astype(int)
        r = np.floor(py * self.sy + self.oy).astype(int)
        cover = np.clip(col(hairs.width) * self.sx * 1.5, 0.35, 1.0) * (1 - 0.65 * t * t)
        alpha = np.broadcast_to(cover, px.shape)
        tone = np.broadcast_to(col(hairs.tone), px.shape)
        ok = (c >= 0) & (c < self.w) & (r >= 0) & (r < self.h)
        return r[ok], c[ok], alpha[ok], tone[ok]

    def _paint(self, parts: list[tuple[Array, Array, Array, Array]]) -> tuple[Array, Array]:
        alpha = np.zeros((self.h, self.w), F)
        tone = np.ones((self.h, self.w), F)
        for r, c, a, k in parts:
            order = np.argsort(a, kind="stable")  # deckendste Punkte zuletzt schreiben
            r, c = r[order], c[order]
            alpha[r, c] = np.maximum(alpha[r, c], a[order])
            tone[r, c] = k[order]
        return alpha, tone

    def _draw_brow(self, image: Array, pose: Pose) -> None:
        # Die Braue bewegt sich in kleinen Stufen, damit ihr Haarbild selten neu entsteht.
        step = round(pose.brow * 40)
        if self._brow_cache is None or self._brow_cache[0] != step:
            hairs = self.rig.brow
            lift = step / 40 * 0.09 * (0.55 + 0.45 * np.minimum(1.0, hairs.x + 1.0))
            alpha, tone = self._paint([self._trace(hairs.x, self.brow_y - lift, hairs, hairs.dy)])
            used = np.flatnonzero(alpha.any(1))
            rows = slice(used[0], used[-1] + 1) if len(used) else slice(0, 0)
            hair = _rgb(self.rig.colors.hair) * tone[rows]
            self._brow_cache = step, (rows, hair, 0.9 * alpha[rows])
        rows, hair, alpha = self._brow_cache[1]
        _blend_to(image[:, rows], hair, alpha)

    def _lash_layer(self, pose: Pose) -> tuple[Array, Array]:
        closed = max(0.0, min(1.0, pose.upper_lid))
        lift = -1.0 + 1.72 * closed  # offen nach oben, geschlossen nach unten
        parts = []
        hairs = self.rig.lower_lashes
        _, low = self._lid_edges(*self.hair_edges[id(hairs)], pose)
        if pose.lower_lid < 0.85:
            parts.append(self._trace(hairs.x, low + 0.035, hairs, hairs.dy))
        hairs = self.rig.upper_lashes
        up, _ = self._lid_edges(*self.hair_edges[id(hairs)], pose)
        parts.append(self._trace(hairs.x, up + hairs.offset, hairs, hairs.dy * lift))
        return self._paint(parts)

    # --- Bildpunkte -> Zeichen --------------------------------------------------

    def _to_cells(self, image: Array, row: int = 0, col: int = 0) -> CellFrame:
        h, w = image.shape[1] // SUB_Y, image.shape[2] // SUB_X
        cells = image.reshape(3, h, SUB_Y, w, SUB_X)
        if self.charset == "blocks":
            halves = image.reshape(3, h, 2, 2, w, SUB_X).mean((3, 5))
            fg, bg = _pack(halves[:, :, 0]), _pack(halves[:, :, 1])
            chars = np.where(fg == bg, 32, ord("▀")).astype(np.int32)
            return CellFrame(chars, np.where(fg == bg, 0, fg), bg)
        color = cells.mean(4).mean(2)
        light = image[0] * 0.30 + image[1] * 0.55 + image[2] * 0.15
        light = light.reshape(h, SUB_Y, w, SUB_X).transpose(0, 2, 1, 3).reshape(h * w, -1)
        mean = light.mean(1, keepdims=True)
        # Ortsfestes Korn: gleichmäßige Flächen bekommen Struktur, ohne zu flimmern.
        grain = self.grain[row:row + h, col:col + w].reshape(h * w, -1)
        form = (light - mean) * 2.2 + grain * (0.1 + mean)
        level = np.clip(mean * 1.05, 0, 1)
        best = np.argmax(np.hstack([form, level]) @ self.glyphs - self.glyph_bias, axis=1)
        chars = self.codes[best].reshape(h, w)
        level = level.reshape(h, w)
        # Feste Streuung vor dem Runden: dunkle Verläufe bleiben weich statt streifig.
        color = np.maximum(color + grain.mean(1).reshape(h, w) * 0.06 * _step(color.max(0), 0, 0.04), 0)
        ink = color * np.minimum(1.75, 1 / np.maximum(color.max(0), 0.05))
        fg = _pack(ink * (0.35 + 0.65 * _step(level, 0.0, 0.5)))
        bg = _pack(color * 0.5)
        chars = np.where(level < 0.010, 32, chars)
        return CellFrame(chars, np.where(chars == 32, 0, fg), bg)


def _blend_to(image: Array, other: Array, alpha: Array) -> None:
    image += (other - image) * alpha


def _pack(color: Array) -> Array:
    """0..1-Farben in 0xRRGGBB, grob gestuft, damit der Diff klein bleibt."""
    c = (np.clip(color, 0, 1) * 255).astype(np.int32) & 0xFC
    return c[0] << 16 | c[1] << 8 | c[2]


class CellTerminal(TerminalRenderer):
    """Schreibt nur geänderte Zellen, gesammelt in einem Schreibvorgang pro Bild."""

    BRIDGE = 3

    def diff(self, frame: CellFrame) -> str:
        out: list[str] = []
        front = self.front
        if front is None or front.chars.shape != frame.chars.shape:
            # Nur beim Start und bei neuer Fenstergröße. In Farbe ganz schwarz füllen,
            # damit auch der Rand zum auslaufenden Bild passt.
            out.append("\x1b[0m\x1b[48;2;0;0;0m\x1b[2J" if self.color else "\x1b[0m\x1b[2J")
            front = CellFrame.blank(frame.width, frame.height)
        changed = frame.chars != front.chars
        if self.color:
            changed |= (frame.fg != front.fg) | (frame.bg != front.bg)
        fg = bg = -1
        for y in np.flatnonzero(changed.any(1)).tolist():
            chars, fgs, bgs = frame.chars[y].tolist(), frame.fg[y].tolist(), frame.bg[y].tolist()
            cursor = -99
            for x in np.flatnonzero(changed[y]).tolist():
                start = cursor if x - cursor <= self.BRIDGE else x
                if start != cursor:
                    out.append(f"\x1b[{y + 1};{x + 1}H")
                for k in range(start, x + 1):
                    if self.color:
                        if bgs[k] != bg:
                            bg = bgs[k]
                            out.append(f"\x1b[48;2;{bg >> 16};{bg >> 8 & 255};{bg & 255}m")
                        if fgs[k] != fg and chars[k] != 32:
                            fg = fgs[k]
                            out.append(f"\x1b[38;2;{fg >> 16};{fg >> 8 & 255};{fg & 255}m")
                    out.append(chr(chars[k]))
                cursor = x + 1
        if out and self.color:
            out.append("\x1b[0m")
        return "".join(out)
