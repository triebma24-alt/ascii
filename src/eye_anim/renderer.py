"""Render-Logik: Rig + Pose -> Zeichenbild -> minimale Terminal-Ausgabe."""

from __future__ import annotations

import math
from typing import TextIO

from eye_anim.layers import IRIS_COLORS, RAMPS, RGB, VIEW, EyeRig, Hair
from eye_anim.states import Pose

MIN_WIDTH = 40
MIN_HEIGHT = 15
CELL_ASPECT = 2.0  # Terminalzellen sind etwa doppelt so hoch wie breit


class Frame:
    """Backbuffer: je Zelle ein Zeichen und eine Farbe (0xRRGGBB, -1 = Standard)."""

    __slots__ = ("width", "height", "chars", "colors")

    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.chars = [" "] * (width * height)
        self.colors = [-1] * (width * height)

    def put(self, x: int, y: int, char: str, color: int = -1) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            i = y * self.width + x
            self.chars[i] = char
            self.colors[i] = color

    def text(self, x: int, y: int, text: str, color: int = -1) -> None:
        for i, char in enumerate(text):
            self.put(x + i, y, char, color)

    def lines(self) -> list[str]:
        w = self.width
        return ["".join(self.chars[y * w:(y + 1) * w]) for y in range(self.height)]


def _noise(x: int, y: int) -> float:
    """Ortsfestes Rauschen 0..1: Struktur ohne Flimmern zwischen den Bildern."""
    n = (x * 374761393 + y * 668265263) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((n ^ (n >> 16)) & 0xFFFF) / 65535


def _shade(rgb: RGB, light: float) -> int:
    """Farbe abdunkeln, grob gestuft, damit der Diff klein bleibt."""
    k = 0.0 if light < 0 else 1.0 if light > 1 else light
    r, g, b = (int(c * k) & 0xF0 for c in rgb)
    return r << 16 | g << 8 | b


def _mix(a: RGB, b: RGB, t: float) -> RGB:
    return tuple(int(p + (q - p) * t) for p, q in zip(a, b))  # type: ignore[return-value]


def _stroke_char(dx: float, dy: float) -> str:
    """Passendes Strichzeichen für eine Richtung in Zellkoordinaten."""
    if abs(dy) < 0.35 * abs(dx):
        return "-"
    if abs(dx) < 0.35 * abs(dy):
        return "|"
    return "\\" if dx * dy > 0 else "/"


class EyeRasterizer:
    """Zeichnet ein Rig in einer Pose. Größenabhängiges wird vorberechnet."""

    def __init__(
        self, rig: EyeRig, width: int, height: int, charset: str = "ascii", iris: str = "blau"
    ) -> None:
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            raise ValueError(f"Mindestgröße ist {MIN_WIDTH}x{MIN_HEIGHT} Zeichen")
        self.rig = rig
        self.width = width
        self.height = height
        self.ramp = RAMPS[charset]
        self.iris_colors = IRIS_COLORS[iris]

        left, top, right, bottom = VIEW
        self.sx = min(width / (right - left), height * CELL_ASPECT / (bottom - top))
        self.sy = self.sx / CELL_ASPECT
        self.ox = width / 2 - (left + right) / 2 * self.sx
        self.oy = height / 2 - (top + bottom) / 2 * self.sy
        self.us = [(c + 0.5 - self.ox) / self.sx for c in range(width)]
        self.vs = [(r + 0.5 - self.oy) / self.sy for r in range(height)]

        lid = rig.lid
        self.columns = [
            (lid.upper(u), lid.lower(u), lid.crease(u), lid.bag(u)) for u in self.us
        ]
        self.grain = [_noise(c, r) for r in range(height) for c in range(width)]
        self.skin = [self._skin_light(u, v) for v in self.vs for u in self.us]

    @staticmethod
    def _skin_light(u: float, v: float) -> float:
        """Grundbeleuchtung der Haut, weich zum Bildrand auslaufend."""
        vignette = 1 - (u / 1.38) ** 4 - ((v + 0.2) / 1.0) ** 6
        if vignette <= 0:
            return 0.0
        brow_bone = 0.16 * math.exp(-((u - 0.45) ** 2) / 0.3 - ((v + 0.76) ** 2) / 0.012)
        cheek = 0.14 * math.exp(-((u - 0.25) ** 2) / 0.4 - ((v - 0.68) ** 2) / 0.03)
        socket = 0.17 * math.exp(-((u + 0.95) ** 2) / 0.05 - ((v + 0.3) ** 2) / 0.09)
        return (0.21 + brow_bone + cheek - socket) * min(1.0, vignette * 1.6)

    def render(self, pose: Pose) -> Frame:
        frame = Frame(self.width, self.height)
        self._draw_surfaces(frame, pose)
        self._draw_glints(frame, pose)
        self._draw_lashes(frame, pose)
        self._draw_brow(frame, pose)
        return frame

    def _lid_edges(self, upper: float, lower: float, pose: Pose) -> tuple[float, float]:
        meet = upper + (lower - upper) * self.rig.lid.meet
        return (
            upper + (meet - upper) * pose.upper_lid,
            lower + (meet - lower) * pose.lower_lid,
        )

    def _iris_center(self, pose: Pose) -> tuple[float, float]:
        iris = self.rig.iris
        return (
            iris.center[0] + pose.gaze_x * iris.travel[0],
            iris.center[1] + pose.gaze_y * iris.travel[1],
        )

    # --- Flächen: Haut, Lider, Augapfel ----------------------------------

    def _draw_surfaces(self, frame: Frame, pose: Pose) -> None:
        lid, palette = self.rig.lid, self.rig.palette
        chars, colors, ramp = frame.chars, frame.colors, self.ramp
        top = len(ramp) - 1
        half_row = 0.5 / self.sy
        closed = max(0.0, min(1.0, pose.upper_lid))
        crease_depth = 0.24 * (1 - 0.6 * closed)

        for c, u in enumerate(self.us):
            upper, lower, crease, bag = self.columns[c]
            inside = lid.inner_x < u < lid.outer_x
            now_up, now_low = self._lid_edges(upper, lower, pose)
            if inside:
                # Die Lidfalte wandert ein Stück mit dem Oberlid.
                crease += (now_up - upper) * 0.12
            for r, v in enumerate(self.vs):
                i = r * self.width + c
                grain = self.grain[i] - 0.5
                if inside and now_up + half_row < v < now_low - half_row * 0.4:
                    light, color = self._eyeball(u, v, now_up, now_low, grain, pose)
                else:
                    light = self.skin[i]
                    if light <= 0:
                        continue
                    base = palette.skin
                    d = v - crease
                    if -0.2 < d < 0.2 and -1.02 < u < 1.2:
                        light -= crease_depth * math.exp(-d * d / 0.0016)
                    if inside and crease < v <= now_up + half_row:
                        # Bewegliches Oberlid: gewölbt, zur Kante hin heller.
                        base = palette.lid
                        t = (v - crease) / max(0.05, now_up - crease)
                        light += 0.22 * math.sin(math.pi * min(1.0, t * 0.85)) - 0.03
                    elif v > now_low - half_row and -1.02 < u < 1.06:
                        d = v - bag
                        light -= (0.05 + 0.24 * pose.bag) * math.exp(-d * d / 0.0014)
                        if d < 0 and inside:
                            # Tränensack: Wulst zwischen Unterlid und Falte.
                            t = (v - now_low) / max(0.05, bag - now_low)
                            light += (0.04 + 0.13 * pose.bag) * math.sin(math.pi * min(1.0, max(0.0, t)))
                    light += grain * 0.09
                    color = _shade(base, 0.46 + light * 1.25)
                level = int(light * top + 0.5)
                char = ramp[0 if level < 0 else top if level > top else level]
                if char != " ":
                    chars[i] = char
                    colors[i] = color

            if inside:
                self._draw_lid_lines(frame, c, u, now_up, now_low, closed)

    def _draw_lid_lines(
        self, frame: Frame, c: int, u: float, now_up: float, now_low: float, closed: float
    ) -> None:
        palette = self.rig.palette
        row = int(now_up * self.sy + self.oy)
        # Wimpernkranz: außen kräftiger als am inneren Augenwinkel.
        frame.put(c, row, "#" if u > -0.1 else "*" if u > -0.75 else "=", _shade(palette.lash, 0.95))
        low = int(now_low * self.sy + self.oy)
        if low > row and closed < 0.97:
            slope = self.rig.lid.lower(u + 0.05) - self.rig.lid.lower(u - 0.05)
            char = "\\" if slope > 0.05 else "/" if slope < -0.05 else "_" if u < -0.4 else "="
            frame.put(c, low, char, _shade(palette.lid, 0.95))

    def _eyeball(
        self, u: float, v: float, now_up: float, now_low: float, grain: float, pose: Pose
    ) -> tuple[float, int]:
        rig = self.rig
        shadow = min(1.0, 0.42 + (v - now_up) / 0.24)  # Schlagschatten des Oberlids
        iris = rig.iris
        cx, cy = self._iris_center(pose)
        # Perspektivische Verkürzung beim Blick zur Seite bzw. nach oben/unten.
        dx = (u - cx) / (1 - 0.13 * pose.gaze_x * pose.gaze_x)
        dy = (v - cy) / (1 - 0.08 * pose.gaze_y * pose.gaze_y)
        r = math.sqrt(dx * dx + dy * dy) / iris.radius

        if r < 1.0:
            pupil = rig.pupil.minimum + (rig.pupil.maximum - rig.pupil.minimum) * pose.pupil
            if r < pupil:
                return 0.0, -1
            t = (r - pupil) / (1 - pupil)
            samples = len(iris.fibres)
            angle = int((math.atan2(dy, dx) / math.tau + 0.5) * samples) % samples
            light = 0.30 + 0.50 * iris.fibres[angle]
            light += 0.24 * math.exp(-((t - 0.22) ** 2) / 0.012)  # Krause
            if iris.crypts[angle] > 0.68 and 0.35 < t < 0.7:
                light -= 0.2
            light += 0.16 * dy / iris.radius  # Licht sammelt sich gegenüber dem Reflex
            if t > 0.78:
                light -= 0.42 * (t - 0.78) / 0.22  # dunkler Limbusring
            light = max(0.12, light * shadow)
            outer, inner = self.iris_colors
            tint = _mix(inner, outer, min(1.0, t * 1.9))
            return light, _shade(tint, 0.42 + 0.72 * light)

        if u < rig.caruncle.end_x + 0.05 * math.sin(v * 25):
            light = 0.52 + grain * 0.4
            return light, _shade(rig.palette.caruncle, 0.6 + 0.4 * light)

        light = 0.95 - 0.36 * u * u - 0.10 * max(0.0, (v - now_low) / 0.3 + 0.5)
        light = light * shadow + grain * 0.07
        if r < 1.12:
            light -= 0.12  # weicher Übergang am Limbus
        # Feine Äderchen in den Augenwinkeln.
        vein = abs(v - 0.02 - 0.05 * math.sin(u * 13) - 0.12 * (abs(u) - 0.6))
        if abs(u) > 0.6 and vein < 0.018 and grain > -0.2:
            return light - 0.25, _shade(rig.palette.vein, 0.95)
        return light, _shade(rig.palette.sclera, 0.35 + 0.7 * light)

    # --- Glanzlichter ------------------------------------------------------

    def _draw_glints(self, frame: Frame, pose: Pose) -> None:
        layer, lid = self.rig.highlight, self.rig.lid
        rest = self.rig.iris.center
        cx, cy = self._iris_center(pose)
        cx = rest[0] + (cx - rest[0]) * layer.follow + pose.glint_x
        cy = rest[1] + (cy - rest[1]) * layer.follow + pose.glint_y
        color = _shade(self.rig.palette.glint, 1.0)
        for glint in layer.glints:
            gx, gy = cx + glint.offset[0], cy + glint.offset[1]
            rx, ry = max(glint.radius[0], 0.6 / self.sx), max(glint.radius[1], 0.55 / self.sy)
            for r in range(int((gy - ry) * self.sy + self.oy), int((gy + ry) * self.sy + self.oy) + 1):
                for c in range(int((gx - rx) * self.sx + self.ox), int((gx + rx) * self.sx + self.ox) + 1):
                    if not (0 <= r < self.height and 0 <= c < self.width):
                        continue
                    u, v = self.us[c], self.vs[r]
                    d = ((u - gx) / rx) ** 2 + ((v - gy) / ry) ** 2
                    if d > 1 or not lid.inner_x < u < lid.outer_x:
                        continue
                    up, low = self._lid_edges(*self.columns[c][:2], pose)
                    if up + 0.6 / self.sy < v < low - 0.6 / self.sy:
                        light = glint.strength * (1.0 if d < 0.7 else 0.85)
                        frame.put(c, r, self.ramp[int(light * (len(self.ramp) - 1))], color)

    # --- Haare ---------------------------------------------------------------

    def _draw_hair(
        self, frame: Frame, x: float, y: float, dx: float, dy: float, bend: float, color: int,
        flat: str = "-",
    ) -> None:
        """Gebogener Strich ab (x, y); `bend` krümmt die Spitze zur Seite."""
        cells = max(abs(dx) * self.sx, abs(dy) * self.sy)
        steps = max(2, int(cells * 2))
        seen = None
        for k in range(1, steps + 1):
            t = k / steps
            c = int((x + dx * t + bend * t * t) * self.sx + self.ox)
            r = int((y + dy * t) * self.sy + self.oy)
            if (c, r) != seen:
                seen = (c, r)
                char = _stroke_char((dx + 2 * bend * t) * self.sx, dy * self.sy)
                frame.put(c, r, flat if char == "-" else char, color)

    def _draw_lashes(self, frame: Frame, pose: Pose) -> None:
        lid = self.rig.lid
        color = _shade(self.rig.palette.lash, 1.0)
        # Offen zeigen die Wimpern nach oben, geschlossen nach unten.
        lift = -1.0 + 1.75 * max(0.0, min(1.0, pose.upper_lid))

        def edges(hair: Hair) -> tuple[float, float]:
            return self._lid_edges(lid.upper(hair.x), lid.lower(hair.x), pose)

        if pose.lower_lid < 0.8:
            for hair in lid.lower_lashes:
                y = edges(hair)[1] + 0.5 / self.sy
                self._draw_hair(
                    frame, hair.x, y, hair.lean * hair.length * 0.6, hair.length, 0.0, color
                )
        for hair in lid.upper_lashes:
            self._draw_hair(
                frame, hair.x, edges(hair)[0], hair.lean * hair.length * 0.55,
                hair.length * lift, hair.lean * hair.length * 0.35, color,
            )

    def _draw_brow(self, frame: Frame, pose: Pose) -> None:
        brow = self.rig.brow
        for n, hair in enumerate(brow.hairs):
            # Die Braue hebt sich in der Mitte und außen stärker als innen.
            lift = pose.brow * 0.09 * (0.55 + 0.45 * min(1.0, hair.x + 1.0))
            y = brow.curve(hair.x) + hair.offset - lift
            slope = (brow.curve(hair.x + 0.05) - brow.curve(hair.x - 0.05)) / 0.1
            norm = math.hypot(hair.lean, 1.0)
            dx = hair.length * hair.lean / norm
            dy = -hair.length / norm + slope * dx
            color = _shade(self.rig.palette.brow, 0.8 + 0.2 * (n % 3) / 2)
            self._draw_hair(frame, hair.x, y, dx, dy, 0.0, color, "=")


class TerminalRenderer:
    """Schreibt nur geänderte Zellen; der Bildschirm wird nie pro Bild gelöscht."""

    ENTER = "\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[0m\x1b[2J"
    LEAVE = "\x1b[0m\x1b[?7h\x1b[?25h\x1b[?1049l"
    # Synchronisierte Ausgabe: unterstützende Terminals zeigen nur fertige Bilder.
    SYNC_ON = "\x1b[?2026h"
    SYNC_OFF = "\x1b[?2026l"
    BRIDGE = 4  # kurze unveränderte Lücken mitschreiben statt Cursor zu setzen

    def __init__(self, stream: TextIO, color: bool = True) -> None:
        self.stream = stream
        self.color = color
        self.front: Frame | None = None

    def enter(self) -> None:
        self.stream.write(self.ENTER)
        self.stream.flush()

    def leave(self) -> None:
        self.stream.write(self.LEAVE)
        self.stream.flush()

    def diff(self, frame: Frame) -> str:
        """Kleinste sinnvolle Escape-Folge vom letzten zum neuen Bild."""
        front = self.front
        out: list[str] = []
        if front is None or (front.width, front.height) != (frame.width, frame.height):
            out.append("\x1b[0m\x1b[2J")  # nur beim Start und bei neuer Fenstergröße
            front = Frame(frame.width, frame.height)
        width = frame.width
        pen = -1
        for y in range(frame.height):
            a, b = y * width, (y + 1) * width
            chars, colors = frame.chars[a:b], frame.colors[a:b]
            old_chars, old_colors = front.chars[a:b], front.colors[a:b]
            if chars == old_chars and (not self.color or colors == old_colors):
                continue
            cursor = -1
            for x in range(width):
                if chars[x] == old_chars[x] and (
                    not self.color or colors[x] == old_colors[x]
                ):
                    continue
                start = cursor if 0 <= cursor and x - cursor <= self.BRIDGE else x
                if start != cursor:
                    out.append(f"\x1b[{y + 1};{x + 1}H")
                for k in range(start, x + 1):
                    if self.color and colors[k] != pen and chars[k] != " ":
                        pen = colors[k]
                        out.append(
                            "\x1b[39m" if pen < 0
                            else f"\x1b[38;2;{pen >> 16};{pen >> 8 & 255};{pen & 255}m"
                        )
                    out.append(chars[k])
                cursor = x + 1
        if pen >= 0:
            out.append("\x1b[39m")
        return "".join(out)

    def present(self, frame: Frame) -> int:
        """Gibt das Bild in einem einzigen Schreibvorgang aus; liefert die Zeichenzahl."""
        data = self.diff(frame)
        self.front = frame
        if data:
            self.stream.write(self.SYNC_ON + data + self.SYNC_OFF)
            self.stream.flush()
        return len(data)
