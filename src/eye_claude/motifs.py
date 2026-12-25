"""Animierte Iris-Motive. Jedes Motiv ist eine Funktion, die eine Scheibe ausmalt.

Koordinaten: x und y laufen über die Iris von -1 bis 1 (y nach unten), `time` in
Sekunden. Alle Bewegungen laufen im Uhrzeigersinn, passend zu den Zeichen im Stern.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

import numpy as np

Array = np.ndarray
RGB = tuple[float, float, float]
F = np.float32
RINGS, ANGLES = 128, 1024  # Auflösung der Polartexturen


@dataclass(frozen=True)
class Disc:
    """Alles, was ein Motiv zum Malen braucht."""

    x: Array
    y: Array
    r: Array
    angle: Array
    time: float
    pupil: float  # 0 eng .. 1 weit
    hole: float  # Radius der dunklen Pupille, 0 ohne Stern
    soft: float  # weiche Kante, etwa ein Bildpunkt


@dataclass(frozen=True)
class Motif:
    paint: Callable[[Disc], Array]  # liefert Farben [Kanal, y, x]
    star: float  # Größe des Claude-Sterns, 0 = Motiv ohne Stern


def _rgb(color: RGB) -> Array:
    return np.array(color, F).reshape(3, 1, 1)


def _mix(a: Array, b: Array, t: Array) -> Array:
    return a + (b - a) * t


def _edge(distance: Array, soft: float) -> Array:
    """1 innerhalb (distance < 0), 0 außerhalb, dazwischen weich."""
    return np.clip(0.5 - distance / (2 * soft), 0, 1)


def _ramp(value: Array, stops: tuple[tuple[float, RGB], ...]) -> Array:
    at = [s[0] for s in stops]
    return np.stack([np.interp(value, at, [s[1][k] for s in stops]) for k in range(3)]).astype(F)


@cache
def _noise(seed: int, rings: int, spokes: int) -> Array:
    """Weiches Rauschen [Radius, Winkel], in beiden Richtungen nahtlos."""
    grid = np.random.default_rng(seed).random((rings, spokes))

    def axis(n: int, knots: int) -> tuple[Array, Array, Array]:
        pos = np.arange(n) / n * knots
        k = pos.astype(int)
        t = pos - k
        return k % knots, (k + 1) % knots, t * t * (3 - 2 * t)

    i0, i1, ti = axis(RINGS, rings)
    j0, j1, tj = axis(ANGLES, spokes)
    top = grid[i0][:, j0] * (1 - tj) + grid[i0][:, j1] * tj
    low = grid[i1][:, j0] * (1 - tj) + grid[i1][:, j1] * tj
    return (top * (1 - ti[:, None]) + low * ti[:, None]).astype(F)


def _sample(texture: Array, r: Array, angle: Array) -> Array:
    i = np.floor(r * RINGS).astype(int) % RINGS
    j = np.floor(angle / math.tau * ANGLES).astype(int) % ANGLES
    return texture[i, j]


# --- Yin und Yang -----------------------------------------------------------


def _yin_yang(d: Disc) -> Array:
    turn = d.time * 0.45
    c, s = math.cos(turn), math.sin(turn)
    x, y = d.x * c + d.y * s, d.y * c - d.x * s
    head = np.hypot(x, y + 0.47)
    tail = np.hypot(x, y - 0.47)
    light = _edge(-x, d.soft)
    light = np.maximum(light, _edge(head - 0.47, d.soft))
    light = light * (1 - _edge(tail - 0.47, d.soft))
    # Die beiden Punkte sind die Pupillen: Sie weiten sich im Dunkeln.
    dot = 0.10 + 0.11 * d.pupil
    light = light * (1 - _edge(head - dot, d.soft))
    light = np.maximum(light, _edge(tail - dot, d.soft))

    silk = _sample(_noise(1, 5, 40), d.r * 0.9 + 0.1 * np.sin(d.angle * 2), d.angle - turn)
    yang = _rgb((1.0, 0.95, 0.84)) * (0.74 + 0.26 * silk)
    yin = _rgb((0.05, 0.09, 0.20)) * (0.5 + 1.3 * silk)
    image = _mix(yin, yang, light)
    rim = np.exp(-(((d.r - 0.91) / 0.035) ** 2))
    return _mix(image, _rgb((1.0, 0.70, 0.26)), 0.9 * rim)


# --- Koi --------------------------------------------------------------------


def _koi_fish(
    image: Array, d: Disc, nose: float, body: RGB, patch: RGB, spots: RGB, seed: int
) -> Array:
    """Ein Koi, der auf einer Kreisbahn um die Pupille schwimmt."""
    track, length = 0.70, 1.36
    s = ((nose - d.angle) % math.tau) * track / length  # 0 Maul .. 1 Schwanzansatz
    s = np.where(s > math.tau * track / length - 0.12, s - math.tau * track / length, s)
    sway = 0.055 * np.clip(s, 0, 1.4) * np.sin(s * 5.5 - d.time * 5.0)
    side = d.r - track - sway

    # Weicher Schatten auf dem Grund.
    near = np.clip(s, 0, 1)
    width = 0.195 * np.clip(np.sin(np.pi * near ** 0.62), 0, 1) ** 0.75 * (1 - 0.35 * near) + 0.012
    in_body = (s > 0) & (s < 1)
    shadow = np.exp(-(((side + 0.05) / (width + 0.07)) ** 2)) * ((s > -0.03) & (s < 1.25))
    image = image * (1 - 0.6 * shadow)

    # Schleierflossen: Schwanz und zwei Brustflossen, mit Strahlen.
    fan = np.clip((s - 0.86) / 0.40, 0, 1)
    fork = 0.18 * fan ** 0.8
    tail = _edge(np.abs(side) - fork, d.soft) * (s > 0.86) * (s < 1.26 - 0.13 * (np.abs(side) < 0.05))
    flap = 0.02 * math.sin(d.time * 3.2 + seed)
    fin_s = (s - 0.36) / 0.13
    fin_c = (np.abs(side) - 0.200 - flap - 0.05 * fin_s) / 0.075
    fins = _edge(np.hypot(fin_s, fin_c) - 1, d.soft * 6)
    rays = 0.72 + 0.28 * np.sin(side * 130 + s * 12)
    veil = np.maximum(tail, fins)
    image = _mix(image, _mix(_rgb(body), _rgb(patch), 0.45) * rays, 0.82 * veil)

    # Körper mit Flecken, Schuppen und rundem Licht.
    marks = _sample(_noise(seed, 6, 9), near * 0.9 + 0.05, (side / 0.39 + 0.5) * 1.6 + near * 5)
    dots = _sample(_noise(seed + 40, 11, 16), near, (side / 0.39 + 0.5) * 1.5 + near * 6)
    skin = _mix(_rgb(body), _rgb(patch), np.clip((marks - 0.47) * 12, 0, 1))
    skin = _mix(skin, _rgb(spots), np.clip((dots - 0.70) * 12, 0, 1))
    across = np.clip(side / np.maximum(width, 0.01), -1, 1)
    scales = 0.93 + 0.07 * np.sin(near * 95) * np.sin(across * 9)
    skin = skin * scales * (1.12 - 0.50 * across ** 2)
    skin = skin * (1 - 0.35 * np.exp(-((across / 0.10) ** 2)) * (near > 0.25))  # Rückenlinie
    eyes = np.exp(-(((s - 0.105) / 0.022) ** 2) - (((np.abs(across) - 0.62) / 0.22) ** 2))
    skin = _mix(skin, _rgb((0.02, 0.02, 0.03)), np.clip(eyes * 1.5, 0, 1))
    return _mix(image, skin, _edge(np.abs(side) - width, d.soft) * in_body)


def _koi(d: Disc) -> Array:
    t = d.time
    wave = _sample(_noise(7, 6, 14), d.r * 0.8 + 0.04 * t, d.angle + 0.3 * np.sin(d.r * 6 + t))
    wave2 = _sample(_noise(8, 9, 22), d.r - 0.05 * t, d.angle - 0.08 * t)
    caustic = np.clip(1 - np.abs(wave - wave2) * 7, 0, 1) ** 2
    rings = 0.5 + 0.5 * np.sin(d.r * 26 - t * 2.6)
    depth = 0.45 + 0.55 * d.r
    water = _rgb((0.01, 0.22, 0.31)) * depth * (0.75 + 0.18 * rings)
    water = water + _rgb((0.10, 0.52, 0.52)) * 0.40 * caustic
    lead = t * 0.55
    image = _koi_fish(water, d, lead, (1.0, 0.95, 0.88), (0.98, 0.24, 0.06), (0.95, 0.30, 0.10), 21)
    return _koi_fish(
        image, d, lead + math.pi, (1.0, 0.55, 0.10), (1.0, 0.86, 0.62), (0.07, 0.05, 0.08), 34
    )


# --- Galaxie ----------------------------------------------------------------


@cache
def _star_field() -> Array:
    rng = np.random.default_rng(12)
    field = np.zeros((RINGS, ANGLES), F)
    for _ in range(230):
        r = math.sqrt(rng.uniform(0.12, 1.0)) * (RINGS - 3)
        i, j = int(r), int(rng.integers(ANGLES))
        wide = max(2, round(ANGLES / (math.tau * r) * 1.1))  # rund trotz Polarraster
        field[i:i + 2, np.arange(j - wide, j + wide + 1) % ANGLES] = rng.uniform(0.35, 1.0)
    return field


def _galaxy(d: Disc) -> Array:
    turn = d.time * 0.30
    twist = d.angle - turn + 2.6 * np.log(d.r + 0.12)
    dust = _sample(_noise(3, 9, 26), d.r, twist)
    haze = _sample(_noise(4, 5, 9), d.r * 0.9, twist)
    arms = (0.5 + 0.5 * np.cos(2 * twist)) ** 1.6 * (0.45 + 0.85 * dust)
    glow = np.exp(-(((d.r - d.hole) / 0.20) ** 2))
    tint = _mix(_rgb((1.0, 0.42, 0.78)), _rgb((0.26, 0.48, 1.0)), np.clip(d.r * 1.5 - 0.45, 0, 1))
    image = _rgb((0.07, 0.03, 0.20)) + _rgb((0.26, 0.08, 0.42)) * haze * 0.7
    image = image + tint * arms * 0.95 + _rgb((1.0, 0.76, 0.46)) * glow * 0.75
    stars = _sample(_star_field(), np.minimum(d.r, 0.99), d.angle - turn)
    twinkle = 0.65 + 0.35 * np.sin(d.time * 3 + stars * 90)
    return image + stars * twinkle


# --- Feuer ------------------------------------------------------------------

_HEAT = (
    (0.0, (0.05, 0.005, 0.01)), (0.25, (0.38, 0.02, 0.01)), (0.45, (0.86, 0.15, 0.02)),
    (0.65, (1.0, 0.46, 0.04)), (0.85, (1.0, 0.80, 0.22)), (1.0, (1.0, 0.97, 0.74)),
)


def _fire(d: Disc) -> Array:
    t = d.time
    out = np.clip((d.r - d.hole) / (1 - d.hole), 0, 1)
    lick = d.angle + 0.16 * np.sin(out * 7 - t * 3.1) + 0.05 * t
    big = _sample(_noise(5, 3, 15), out * 0.55 - t * 0.33, lick)
    small = _sample(_noise(6, 7, 44), out * 0.8 - t * 0.62, lick)
    heat = 1.02 - 1.05 * out + (big - 0.5) * 1.35 + (small - 0.5) * 0.65
    return _ramp(np.clip(heat, 0, 1), _HEAT)


# --- Drache -----------------------------------------------------------------


def _dragon(d: Disc) -> Array:
    fibre = _sample(_noise(9, 4, 150), d.r + 0.02 * np.sin(d.angle * 9), d.angle)
    blotch = _sample(_noise(10, 6, 24), d.r, d.angle + 0.5 * d.r)
    ember = 0.5 + 0.5 * math.sin(d.time * 1.6)
    # Schlitzpupille: im Hellen ein Strich, im Dunkeln weit offen.
    opening = (0.055 + 0.30 * d.pupil) * np.sqrt(np.clip(1 - (d.y / 0.90) ** 2, 0, 1))
    gap = np.abs(d.x) - opening
    near = np.exp(-np.clip(gap, 0, None) / 0.13)
    image = _ramp(
        np.clip(d.r * 0.85 + (blotch - 0.5) * 0.5 - near * 0.35, 0, 1),
        ((0.0, (1.0, 0.82, 0.20)), (0.45, (0.80, 0.76, 0.10)), (0.75, (0.18, 0.62, 0.20)),
         (1.0, (0.03, 0.30, 0.16))),
    )
    image = image * (0.40 + 0.85 * fibre)
    image = image + _rgb((1.0, 0.30, 0.02)) * near * (0.35 + 0.35 * ember)
    inside = _edge(gap, d.soft) * (np.abs(d.y) < 0.90)
    return _mix(image, _rgb((0.01, 0.005, 0.01)), inside)


# --- Lotus ------------------------------------------------------------------


def _lotus(d: Disc) -> Array:
    breath = 0.025 * math.sin(d.time * 1.3)
    image = _rgb((0.03, 0.16, 0.20)) * (0.7 + 0.6 * _sample(_noise(13, 6, 18), d.r, d.angle))
    layers = (
        (12, 0.97, 0.12, (0.62, 0.10, 0.42), (0.98, 0.40, 0.66)),
        (10, 0.80, -0.17, (0.84, 0.22, 0.52), (1.0, 0.62, 0.78)),
        (8, 0.62, 0.23, (0.98, 0.48, 0.66), (1.0, 0.88, 0.86)),
    )
    for count, reach, speed, inner, outer in layers:
        reach += breath
        slot = math.tau / count
        across = np.abs(((d.angle - speed * d.time) % slot) / slot * 2 - 1)  # 0 Blattmitte
        # Blattform: bauchig, mit Spitze außen.
        tip = d.hole + (reach - d.hole) * (1 - across ** 1.9 * 0.62)
        t = np.clip((d.r - d.hole) / (reach - d.hole), 0, 1)
        vein = 1 - 0.22 * np.exp(-((across / 0.10) ** 2)) - 0.08 * np.cos(across * 22)
        petal = _mix(_rgb(inner), _rgb(outer), t) * vein * (1.08 - 0.62 * across ** 2.5)
        image = image * (1 - 0.55 * _edge(d.r - tip - 0.05, 0.05))  # Schatten darunter
        image = _mix(image, petal, _edge(d.r - tip, d.soft))
    pollen = np.exp(-(((d.r - d.hole - 0.035) / 0.035) ** 2)) * (0.6 + 0.4 * np.sin(d.angle * 30))
    return _mix(image, _rgb((1.0, 0.80, 0.25)), np.clip(pollen, 0, 1))


MOTIFS: dict[str, Motif] = {
    "yinyang": Motif(_yin_yang, star=0.0),
    "koi": Motif(_koi, star=0.62),
    "galaxie": Motif(_galaxy, star=0.72),
    "feuer": Motif(_fire, star=0.80),
    "drache": Motif(_dragon, star=0.0),
    "lotus": Motif(_lotus, star=0.66),
}
