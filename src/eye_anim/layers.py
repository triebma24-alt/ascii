"""Rig-Daten des Auges: reine Beschreibung der Ebenen, keine Render-Logik.

Koordinaten sind "Augeneinheiten": x läuft vom inneren (-1) zum äußeren (+1)
Augenwinkel, y nach unten. Eine Einheit ist in beide Richtungen gleich lang;
die Umrechnung in Terminalzellen übernimmt der Renderer.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

Point = tuple[float, float]
RGB = tuple[int, int, int]

# Von dunkel nach hell (auf dunklem Terminal: dichteres Zeichen = heller).
RAMPS = {
    "ascii": " .:-=+*#%@",
    "blocks": " ·░░▒▒▓▓██",
}

# Sichtbarer Ausschnitt in Augeneinheiten: links, oben, rechts, unten.
VIEW = (-1.38, -1.17, 1.38, 0.74)


@dataclass(frozen=True)
class Curve:
    """Glatte Kurve y(x) durch Stützpunkte (Catmull-Rom/Hermite)."""

    points: tuple[Point, ...]

    def __call__(self, x: float) -> float:
        pts = self.points
        if x <= pts[0][0]:
            return pts[0][1]
        if x >= pts[-1][0]:
            return pts[-1][1]
        i = 0
        while x > pts[i + 1][0]:
            i += 1
        (x0, y0), (x1, y1) = pts[i], pts[i + 1]
        h = x1 - x0
        m0 = self._slope(i)
        m1 = self._slope(i + 1)
        t = (x - x0) / h
        t2, t3 = t * t, t * t * t
        return (
            (2 * t3 - 3 * t2 + 1) * y0
            + (t3 - 2 * t2 + t) * h * m0
            + (3 * t2 - 2 * t3) * y1
            + (t3 - t2) * h * m1
        )

    def _slope(self, i: int) -> float:
        a = self.points[max(i - 1, 0)]
        b = self.points[min(i + 1, len(self.points) - 1)]
        return (b[1] - a[1]) / (b[0] - a[0])


@dataclass(frozen=True)
class Hair:
    """Ein Haar: Wurzel-x, Länge, seitliche Neigung, Versatz quer zur Kurve."""

    x: float
    length: float
    lean: float
    offset: float = 0.0


@dataclass(frozen=True)
class LidLayer:
    inner_x: float
    outer_x: float
    upper: Curve  # Oberlidkante, offen
    lower: Curve  # Unterlidkante, offen
    crease: Curve  # Lidfalte
    bag: Curve  # Falte unter dem Tränensack
    meet: float  # 0 = Lider treffen sich oben, 1 = unten
    upper_lashes: tuple[Hair, ...]
    lower_lashes: tuple[Hair, ...]


@dataclass(frozen=True)
class BrowLayer:
    curve: Curve
    hairs: tuple[Hair, ...]


@dataclass(frozen=True)
class IrisLayer:
    center: Point
    radius: float
    travel: Point  # maximale Verschiebung bei Blick = ±1
    fibres: tuple[float, ...]  # Helligkeit der Stromafasern über den Winkel
    crypts: tuple[float, ...]  # dunkle Krypten über den Winkel


@dataclass(frozen=True)
class PupilLayer:
    minimum: float  # Anteil am Irisradius
    maximum: float


@dataclass(frozen=True)
class Glint:
    offset: Point
    radius: Point
    strength: float


@dataclass(frozen=True)
class HighlightLayer:
    glints: tuple[Glint, ...]
    follow: float  # wie stark der Reflex dem Blick folgt (Hornhaut < 1)


@dataclass(frozen=True)
class CaruncleLayer:
    """Tränenkarunkel im inneren Augenwinkel."""

    end_x: float


@dataclass(frozen=True)
class Palette:
    skin: RGB = (226, 168, 136)
    lid: RGB = (214, 146, 120)
    sclera: RGB = (240, 238, 232)
    caruncle: RGB = (232, 132, 128)
    vein: RGB = (214, 120, 112)
    lash: RGB = (150, 104, 80)
    brow: RGB = (158, 112, 82)
    glint: RGB = (255, 255, 255)


IRIS_COLORS: dict[str, tuple[RGB, RGB]] = {
    # Name: (äußere Farbe, Farbe um die Pupille)
    "blau": ((88, 158, 226), (196, 206, 170)),
    "grün": ((96, 176, 120), (208, 176, 96)),
    "braun": ((176, 112, 62), (222, 158, 84)),
    "grau": ((150, 168, 184), (206, 206, 196)),
}


@dataclass(frozen=True)
class EyeRig:
    lid: LidLayer
    brow: BrowLayer
    iris: IrisLayer
    pupil: PupilLayer
    highlight: HighlightLayer
    caruncle: CaruncleLayer
    palette: Palette = field(default_factory=Palette)


def _periodic_noise(rng: random.Random, knots: int, samples: int) -> list[float]:
    values = [rng.random() for _ in range(knots)]
    out = []
    for i in range(samples):
        pos = i / samples * knots
        k = int(pos)
        t = pos - k
        t = t * t * (3 - 2 * t)
        out.append(values[k % knots] * (1 - t) + values[(k + 1) % knots] * t)
    return out


def _lashes(
    rng: random.Random, count: int, x0: float, x1: float, length: float, lean: Point
) -> tuple[Hair, ...]:
    hairs = []
    for i in range(count):
        t = i / (count - 1)
        profile = 0.6 + 0.4 * math.sin(math.pi * min(1.0, 0.15 + t * 0.75))
        hairs.append(
            Hair(
                x=x0 + (x1 - x0) * t,
                length=length * profile * rng.uniform(0.85, 1.15),
                lean=lean[0] + (lean[1] - lean[0]) * t + rng.uniform(-0.08, 0.08),
            )
        )
    return tuple(hairs)


def _brow_hairs(rng: random.Random, count: int) -> tuple[Hair, ...]:
    hairs = []
    for i in range(count):
        t = (i + rng.random()) / count
        thickness = 0.105 * min(1.0, 0.45 + t * 2.5) * (1 - 0.8 * max(0.0, t - 0.45) / 0.55)
        hairs.append(
            Hair(
                x=-1.02 + 2.2 * t,
                length=rng.uniform(0.09, 0.17),
                lean=0.35 + 2.6 * min(1.0, t * 1.5) + rng.uniform(-0.2, 0.2),
                offset=rng.uniform(-1, 1) * thickness,
            )
        )
    return tuple(hairs)


def build_eye(seed: int = 7) -> EyeRig:
    """Erzeugt das Standardauge. Gleicher Seed ergibt exakt gleiche Haare/Fasern."""
    rng = random.Random(seed)
    samples = 360
    coarse = _periodic_noise(rng, 26, samples)
    fine = _periodic_noise(rng, 64, samples)
    return EyeRig(
        lid=LidLayer(
            inner_x=-1.0,
            outer_x=1.0,
            upper=Curve(
                ((-1.0, 0.15), (-0.88, 0.05), (-0.62, -0.23), (-0.3, -0.41), (0.0, -0.46),
                 (0.32, -0.42), (0.64, -0.28), (0.87, -0.09), (1.0, 0.03))
            ),
            lower=Curve(
                ((-1.0, 0.15), (-0.86, 0.19), (-0.6, 0.235), (-0.28, 0.30), (0.05, 0.345),
                 (0.38, 0.335), (0.68, 0.25), (0.88, 0.13), (1.0, 0.03))
            ),
            crease=Curve(
                ((-1.0, -0.06), (-0.7, -0.36), (-0.3, -0.575), (0.0, -0.625), (0.35, -0.585),
                 (0.7, -0.44), (1.0, -0.2), (1.18, -0.04))
            ),
            bag=Curve(
                ((-1.0, 0.27), (-0.7, 0.41), (-0.3, 0.53), (0.1, 0.57), (0.5, 0.52),
                 (0.85, 0.36), (1.05, 0.2))
            ),
            meet=0.86,
            upper_lashes=_lashes(rng, 25, -0.74, 1.0, 0.2, (-0.45, 1.25)),
            lower_lashes=_lashes(rng, 15, -0.45, 0.93, 0.085, (-0.3, 0.9)),
        ),
        brow=BrowLayer(
            curve=Curve(
                ((-1.04, -0.76), (-0.6, -0.87), (-0.1, -0.955), (0.4, -0.985),
                 (0.8, -0.9), (1.2, -0.7))
            ),
            hairs=_brow_hairs(rng, 190),
        ),
        iris=IrisLayer(
            center=(0.02, -0.06),
            radius=0.40,
            travel=(0.44, 0.2),
            fibres=tuple(0.55 * a + 0.45 * b for a, b in zip(coarse, fine)),
            crypts=tuple(_periodic_noise(rng, 17, samples)),
        ),
        pupil=PupilLayer(minimum=0.2, maximum=0.68),
        highlight=HighlightLayer(
            glints=(
                Glint((-0.14, -0.14), (0.085, 0.07), 1.0),
                Glint((0.15, 0.15), (0.04, 0.035), 0.8),
            ),
            follow=0.8,
        ),
        caruncle=CaruncleLayer(end_x=-0.82),
    )
