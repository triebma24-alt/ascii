"""Rig-Daten des detaillierten Auges: Geometrie, Haare, Texturen, Farben.

Koordinaten wie in `eye_anim.layers`: x von -1 (innen) bis +1 (außen), y nach
unten. Lidform, Falten und Bewegungsgrenzen stammen aus dem ersten Rig, damit
beide Versionen dieselben Posen verstehen.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from eye_anim.layers import VIEW, Curve, LidLayer, build_eye
from eye_claude.shapes import CLAUDE_STAR

RGB = tuple[float, float, float]
Array = np.ndarray

__all__ = ["VIEW", "IRIS_COLORS", "Colors", "DetailRig", "Hairs", "build_detail_eye"]


@dataclass(frozen=True)
class Colors:
    skin: RGB = (0.90, 0.64, 0.51)
    flush: RGB = (0.84, 0.42, 0.37)  # durchblutete Stellen
    sclera: RGB = (0.95, 0.94, 0.91)
    vein: RGB = (0.80, 0.26, 0.24)
    caruncle: RGB = (0.90, 0.47, 0.44)
    waterline: RGB = (0.96, 0.68, 0.62)
    hair: RGB = (0.13, 0.075, 0.05)
    limbus: RGB = (0.05, 0.07, 0.11)
    pupil: RGB = (0.02, 0.015, 0.02)
    star: RGB = (0.851, 0.467, 0.341)  # Claude-Koralle #D97757
    star_core: RGB = (1.0, 0.70, 0.55)


@dataclass(frozen=True)
class Lighting:
    """Dunkle Szene: Nur Iris und Stern leuchten, alles andere liegt im Schatten."""

    skin: float = 0.92  # Helligkeit der Haut direkt am Auge
    skin_color: float = 0.85  # Farbsättigung der Haut
    reach: tuple[float, float] = (0.98, 0.70)  # Ausdehnung des Lichtscheins (x, y)
    sclera: float = 0.42
    waterline: float = 0.42
    hair: float = 0.30
    iris: float = 1.35
    star_color: float = 0.65  # Farbsättigung des Claude-Sterns, 1 = volles Koralle


# Name: Außenring, Mitte, Krause um die Pupille
IRIS_COLORS: dict[str, tuple[RGB, RGB, RGB]] = {
    "blau": ((0.10, 0.27, 0.50), (0.32, 0.62, 0.86), (0.80, 0.80, 0.58)),
    "grün": ((0.09, 0.28, 0.20), (0.34, 0.62, 0.40), (0.84, 0.68, 0.32)),
    "braun": ((0.22, 0.11, 0.06), (0.52, 0.30, 0.14), (0.82, 0.54, 0.24)),
    "grau": ((0.20, 0.25, 0.31), (0.56, 0.65, 0.71), (0.80, 0.78, 0.68)),
}


@dataclass(frozen=True)
class Hairs:
    """Viele Haare als Felder: Wurzel, Richtung, Krümmung, Dicke, Helligkeit."""

    x: Array
    offset: Array
    dx: Array
    dy: Array
    bend: Array
    width: Array
    tone: Array


@dataclass(frozen=True)
class DetailRig:
    lid: LidLayer
    folds: tuple[tuple[Curve, float], ...]  # zusätzliche Hautfalten mit Tiefe
    brow_curve: Curve
    brow: Hairs
    upper_lashes: Hairs
    lower_lashes: Hairs
    iris_center: tuple[float, float]
    iris_radius: float
    travel: tuple[float, float]
    iris_light: Array  # Polartextur [Radius, Winkel]
    iris_warm: Array  # Farbmischung zur Krause [Radius, Winkel]
    veins: Array  # Äderchen auf dem Augapfel [y, x], deckt -1.6..1.6 ab
    star: Array  # weiche Maske des Claude-Sterns [y, x], deckt -1..1 ab
    star_size: tuple[float, float]  # Anteil am Irisradius: eng, weit
    colors: Colors
    lighting: Lighting


def _ring_noise(rng: np.random.Generator, knots: int, samples: int) -> Array:
    values = rng.random(knots)
    pos = np.arange(samples) / samples * knots
    k = pos.astype(int)
    t = pos - k
    t = t * t * (3 - 2 * t)
    return values[k % knots] * (1 - t) + values[(k + 1) % knots] * t


def _iris_texture(rng: np.random.Generator) -> tuple[Array, Array]:
    radii, angles = 96, 1440
    t = np.linspace(0, 1, radii)[:, None]
    base = np.arange(angles)
    layers = []
    for knots, sway in ((46, 10), (110, 7), (230, 4)):
        # Fasern laufen leicht wellig von der Pupille nach außen.
        noise = _ring_noise(rng, knots, angles)
        drift = _ring_noise(rng, 19, angles) - 0.5
        shift = (sway * np.sin(t * 5 + drift[None, :] * 9)).astype(int)
        layers.append(noise[(base[None, :] + shift) % angles])
    fibre = 0.40 * layers[0] + 0.35 * layers[1] + 0.25 * layers[2]
    fibre = np.clip((fibre - 0.5) * 2.1 + 0.5, 0, 1)

    edge = 0.27 + 0.07 * (_ring_noise(rng, 24, angles) - 0.5)[None, :]
    collarette = np.exp(-((t - edge) ** 2) / 0.0028)
    light = 0.30 + 0.62 * fibre + 0.30 * collarette
    # Krypten: dunkle, rautenförmige Lücken im Stroma.
    for _ in range(34):
        a, r = rng.integers(angles), rng.uniform(0.32, 0.72)
        da = (base - a + angles // 2) % angles - angles // 2
        shape = np.abs(da[None, :]) / rng.uniform(12, 30) + np.abs(t - r) / rng.uniform(0.06, 0.15)
        light -= 0.42 * np.clip(1.15 - shape, 0, 1)
    # Kontraktionsfurchen und feine Pigmentpunkte.
    for r in (0.60, 0.72, 0.84):
        wave = r + 0.012 * np.sin(base[None, :] / angles * math.tau * 9 + r * 20)
        light -= 0.13 * np.exp(-((t - wave) ** 2) / 0.00022)
    for _ in range(16):
        a, r = rng.integers(angles), rng.uniform(0.4, 0.9)
        da = (base - a + angles // 2) % angles - angles // 2
        light -= 0.4 * np.exp(-((da[None, :] / 7) ** 2) - ((t - r) / 0.02) ** 2)
    warm = np.clip(1.25 - t / (edge + 0.12) + 0.35 * (fibre - 0.5), 0, 1)
    return np.clip(light, 0.04, 1.2).astype(np.float32), warm.astype(np.float32)


def _vein_texture(rng: np.random.Generator) -> Array:
    height, width = 420, 1280
    out = np.zeros((height, width), np.float32)

    def grow(x: float, y: float, angle: float, power: float, steps: int) -> None:
        heading = angle
        for n in range(steps):
            heading += rng.normal(0, 0.24) + (angle - heading) * 0.12
            x += math.cos(heading) * 1.6
            y += math.sin(heading) * 1.6
            i, j = int(y), int(x)
            if not (1 <= i < height - 1 and 1 <= j < width - 1):
                return
            fade = power * (1 - n / steps)
            out[i, j - 1:j + 2] = np.maximum(out[i, j - 1:j + 2], fade)
            out[i + 1, j] = max(out[i + 1, j], fade * 0.7)
            if steps > 25 and rng.random() < 0.05:
                grow(x, y, angle + rng.choice((-0.6, 0.6)), fade * 0.8, steps // 2)

    for side in (0, 1):
        for _ in range(17):
            x = rng.uniform(170, 230) if side == 0 else rng.uniform(1050, 1110)
            facing = 0.0 if side == 0 else math.pi
            grow(x, rng.uniform(90, 330), facing + rng.normal(0, 0.3),
                 rng.uniform(0.35, 0.95), int(rng.uniform(50, 150)))
    return out


def _star_mask(size: int = 192, oversample: int = 3) -> Array:
    """Füllt den Umriss per Even-odd-Regel und glättet ihn durch Mitteln."""
    n = size * oversample
    axis = (np.arange(n) + 0.5) / n * 2 - 1
    x, y = np.meshgrid(axis, axis)
    inside = np.zeros((n, n), bool)
    points = CLAUDE_STAR
    for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
        if y0 != y1:
            crosses = (y0 > y) != (y1 > y)
            inside ^= crosses & (x < (x1 - x0) * (y - y0) / (y1 - y0) + x0)
    return inside.reshape(size, oversample, size, oversample).mean((1, 3)).astype(np.float32)


def _lashes(
    rng: np.random.Generator, count: int, x0: float, x1: float, length: float,
    lean0: float, lean1: float, width: tuple[float, float],
) -> Hairs:
    t = np.sort(rng.random(count) * 0.35 + np.linspace(0, 0.65, count))
    # Wimpern stehen in kleinen Büscheln, deren Spitzen zusammenlaufen.
    group = np.round(t * count / 4)
    lean = lean0 + (lean1 - lean0) * t + 0.22 * np.sin(group * 2.4) + rng.normal(0, 0.05, count)
    size = length * (0.62 + 0.45 * np.sin(np.pi * np.clip(0.12 + t * 0.78, 0, 1)))
    size *= rng.uniform(0.7, 1.12, count)
    return Hairs(
        x=x0 + (x1 - x0) * t,
        offset=rng.uniform(-0.008, 0.008, count),
        dx=lean * size * 0.5,
        dy=size,
        bend=lean * size * 0.45,
        width=rng.uniform(*width, count),
        tone=rng.uniform(0.6, 1.3, count),
    )


def _brow(rng: np.random.Generator, count: int, curve: Curve) -> Hairs:
    t = np.sort(rng.random(count))
    x = -1.02 + 2.2 * t
    thick = 0.115 * np.minimum(1, 0.5 + t * 2.2) * (1 - 0.85 * np.clip(t - 0.42, 0, 1) / 0.58)
    offset = np.clip(rng.normal(0, 0.48, count), -1, 1) * thick
    lean = 0.25 + 2.9 * np.minimum(1, t * 1.45) + rng.normal(0, 0.22, count)
    # Obere Haare fallen nach unten, untere wachsen nach oben: so entsteht der Kamm.
    rise = 1.0 - 0.9 * np.clip(-offset / np.maximum(thick, 0.01), 0, 1) * np.minimum(1, t * 3)
    size = rng.uniform(0.09, 0.19, count) * (1 - 0.35 * t)
    norm = np.hypot(lean, 1)
    slope = np.array([(curve(v + 0.05) - curve(v - 0.05)) / 0.1 for v in x])
    dx = size * lean / norm
    return Hairs(
        x=x, offset=offset, dx=dx, dy=-size * rise / norm + slope * dx,
        bend=size * 0.12 * np.ones(count),
        width=rng.uniform(0.003, 0.007, count),
        tone=rng.uniform(0.7, 2.1, count),
    )


def build_detail_eye(seed: int = 11) -> DetailRig:
    """Baut das Rig. Gleicher Seed ergibt dieselben Haare, Fasern und Adern."""
    rng = np.random.default_rng(seed)
    base = build_eye()
    light, warm = _iris_texture(rng)

    def shifted(curve: Curve, dy: float, squash: float = 1.0) -> Curve:
        return Curve(tuple((x, y * squash + dy) for x, y in curve.points))

    crow = [
        Curve(((1.04, 0.02 + k * 0.05), (1.16, 0.0 + k * 0.10), (1.34, -0.02 + k * 0.17)))
        for k in (-1, 0, 1, 2)
    ]
    return DetailRig(
        lid=base.lid,
        folds=(
            (shifted(base.lid.crease, -0.055), 0.10),
            (shifted(base.lid.crease, 0.05, 0.96), 0.07),
            (shifted(base.lid.bag, -0.09, 0.95), 0.06),
            (shifted(base.lid.bag, 0.07, 0.95), 0.06),
            *((curve, 0.09) for curve in crow),
        ),
        brow_curve=base.brow.curve,
        brow=_brow(rng, 1000, base.brow.curve),
        upper_lashes=_lashes(rng, 96, -0.80, 1.01, 0.27, -0.55, 1.35, (0.004, 0.0075)),
        lower_lashes=_lashes(rng, 50, -0.55, 0.95, 0.105, -0.4, 1.0, (0.0025, 0.0045)),
        iris_center=base.iris.center,
        iris_radius=0.42,
        travel=base.iris.travel,
        iris_light=light,
        iris_warm=warm,
        veins=_vein_texture(rng),
        star=_star_mask(),
        star_size=(0.36, 0.66),
        colors=Colors(),
        lighting=Lighting(),
    )
