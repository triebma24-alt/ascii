"""Fischarten: Körperform, Verhalten und gezeichnete Haut.

Neue Arten kommen als Eintrag in SPECIES dazu. Die Haut ist eine kleine Textur
[Kanal, Länge, Breite] von der Nase bis zur Schwanzwurzel.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

Array = np.ndarray
F = np.float32
SKIN_LENGTH, SKIN_WIDTH = 96, 25

WHITE, RED, INK = (0.97, 0.93, 0.86), (0.98, 0.25, 0.07), (0.07, 0.07, 0.10)
GOLD, ORANGE = (1.0, 0.70, 0.16), (1.0, 0.45, 0.06)


def smooth_noise(rng: np.random.Generator, h: int, w: int, step_y: float, step_x: float) -> Array:
    """Weiches Rauschen von etwa -1 bis 1 mit Flecken der Größe `step`."""
    grid = rng.random((int(h / step_y) + 3, int(w / step_x) + 3)).astype(F) * 2 - 1
    y, x = np.arange(h) / step_y, np.arange(w) / step_x
    i, j = y.astype(int), x.astype(int)
    ty, tx = (y - i)[:, None], (x - j)[None, :]
    ty, tx = ty * ty * (3 - 2 * ty), tx * tx * (3 - 2 * tx)
    top = grid[i][:, j] * (1 - tx) + grid[i][:, j + 1] * tx
    low = grid[i + 1][:, j] * (1 - tx) + grid[i + 1][:, j + 1] * tx
    return (top * (1 - ty) + low * ty).astype(F)


def _plain(color: tuple[float, float, float]) -> Array:
    return np.tile(np.array(color, F)[:, None, None], (1, SKIN_LENGTH, SKIN_WIDTH))


def _patch(skin: Array, color: tuple[float, float, float], mask: Array) -> None:
    skin += (np.array(color, F)[:, None, None] - skin) * np.clip(mask, 0, 1)


def _spots(rng: np.random.Generator, size: float, share: float) -> Array:
    """Scharf begrenzte Flecken, die etwa `share` der Haut bedecken."""
    noise = smooth_noise(rng, SKIN_LENGTH, SKIN_WIDTH, size, size * 0.8)
    return (noise - np.quantile(noise, 1 - share)) * 9


def _kohaku(rng: np.random.Generator) -> Array:
    skin = _plain(WHITE)
    _patch(skin, RED, _spots(rng, 17, 0.48))
    return skin


def _sanke(rng: np.random.Generator) -> Array:
    skin = _kohaku(rng)
    _patch(skin, INK, _spots(rng, 7, 0.13))
    return skin


def _showa(rng: np.random.Generator) -> Array:
    skin = _plain(INK)
    _patch(skin, RED, _spots(rng, 15, 0.42))
    _patch(skin, WHITE, _spots(rng, 13, 0.26))
    return skin


def _tancho(rng: np.random.Generator) -> Array:
    skin = _plain(WHITE)
    s = np.arange(SKIN_LENGTH)[:, None] / SKIN_LENGTH
    q = np.linspace(-1, 1, SKIN_WIDTH)[None, :]
    _patch(skin, RED, (1 - ((s - 0.17) / 0.075) ** 2 - (q / 0.72) ** 2) * 4)
    return skin


def _ogon(rng: np.random.Generator) -> Array:
    skin = _plain(GOLD)
    return skin * (1 + 0.10 * smooth_noise(rng, SKIN_LENGTH, SKIN_WIDTH, 12, 8))


def _asagi(rng: np.random.Generator) -> Array:
    skin = _plain((0.34, 0.52, 0.74))
    q = np.abs(np.linspace(-1, 1, SKIN_WIDTH))[None, :]
    _patch(skin, ORANGE, np.broadcast_to((q - 0.62) * 6, skin.shape[1:]))
    skin[:, :15] = np.array((0.80, 0.85, 0.90), F)[:, None, None]
    return skin


def _goldfish(rng: np.random.Generator) -> Array:
    skin = _plain(ORANGE)
    _patch(skin, GOLD, _spots(rng, 20, 0.3) * 0.5)
    return skin


def _veiltail(rng: np.random.Generator) -> Array:
    skin = _plain(WHITE)
    _patch(skin, ORANGE, _spots(rng, 22, 0.62))
    return skin


def _minnow(rng: np.random.Generator) -> Array:
    skin = _plain((0.62, 0.78, 0.80))
    skin[:, :, 10:15] *= 0.55
    return skin


def _catfish(rng: np.random.Generator) -> Array:
    skin = _plain((0.30, 0.27, 0.20))
    _patch(skin, (0.13, 0.13, 0.11), _spots(rng, 6, 0.4) * 0.4)
    return skin


@dataclass(frozen=True)
class Species:
    """Längen beziehen sich auf die halbe Teichhöhe, Körpermaße auf die Fischlänge."""

    paint: Callable[[np.random.Generator], Array]
    fins: tuple[float, float, float]
    length: tuple[float, float]
    girth: float = 0.125  # größte halbe Körperbreite
    tail: float = 0.26
    tail_spread: float = 0.115
    pectoral: float = 0.13
    speed: float = 0.17
    turn: float = 1.0  # Bogenmaß pro Sekunde
    depth: tuple[float, float] = (0.05, 0.55)  # 0 = Oberfläche, 1 = Grund
    scales: float = 0.16
    appetite: float = 1.0
    schooling: bool = False
    barbels: bool = False


KOI = ("kohaku", "showa", "ogon", "tancho", "asagi", "sanke")
SPECIES: dict[str, Species] = {
    "kohaku": Species(_kohaku, (0.97, 0.88, 0.82), (0.54, 0.63)),
    "showa": Species(_showa, (0.55, 0.50, 0.52), (0.54, 0.63)),
    "ogon": Species(_ogon, (1.0, 0.78, 0.34), (0.50, 0.59), scales=0.26),
    "tancho": Species(_tancho, (0.97, 0.93, 0.90), (0.49, 0.58)),
    "asagi": Species(_asagi, (0.95, 0.52, 0.26), (0.50, 0.59), scales=0.34),
    "sanke": Species(_sanke, (0.96, 0.90, 0.86), (0.52, 0.61)),
    "goldfisch": Species(
        _goldfish, (1.0, 0.55, 0.16), (0.26, 0.31), girth=0.15, tail=0.34, tail_spread=0.17,
        pectoral=0.12, speed=0.15, turn=2.4, scales=0.10,
    ),
    "schleierschwanz": Species(
        _veiltail, (1.0, 0.72, 0.52), (0.27, 0.32), girth=0.18, tail=0.62, tail_spread=0.30,
        pectoral=0.15, speed=0.10, turn=1.8, scales=0.10,
    ),
    "wels": Species(
        _catfish, (0.24, 0.22, 0.17), (0.78, 0.86), girth=0.10, tail=0.18, tail_spread=0.07,
        pectoral=0.11, speed=0.08, turn=0.8, depth=(0.72, 0.85), scales=0.0, appetite=0.3,
        barbels=True,
    ),
    "elritze": Species(
        _minnow, (0.55, 0.70, 0.72), (0.11, 0.13), girth=0.12, tail=0.28, tail_spread=0.13,
        pectoral=0.0, speed=0.24, turn=4.5, depth=(0.25, 0.45), scales=0.0, appetite=0.7,
        schooling=True,
    ),
}


def paint_skin(name: str, rng: np.random.Generator) -> Array:
    """Muster der Art plus Schuppennetz und dunkler Rückenlinie."""
    species = SPECIES[name]
    skin = species.paint(rng).astype(F)
    s, q = np.arange(SKIN_LENGTH)[:, None], np.arange(SKIN_WIDTH)[None, :]
    net = np.abs(np.sin(s * 0.75 + q * 0.8)) * np.abs(np.sin(s * 0.75 - q * 0.8))
    body = np.clip((s / SKIN_LENGTH - 0.2) * 12, 0, 1)  # der Kopf ist glatt
    skin *= 1 - species.scales * body * (1 - net)
    ridge = np.exp(-(((q - SKIN_WIDTH // 2) / 1.3) ** 2)) * np.exp(-(((s / SKIN_LENGTH - 0.5) / 0.2) ** 2))
    return (skin * (1 - 0.30 * ridge)).astype(F)


def girth_profile(samples: int = 128) -> Array:
    """Halbe Körperbreite von der Nase (0) bis zur Schwanzwurzel (1), größter Wert 1."""
    s = np.linspace(0, 1, samples)
    points = ((0, 0.10), (0.04, 0.42), (0.10, 0.66), (0.20, 0.88), (0.34, 1.0), (0.50, 0.93),
              (0.68, 0.66), (0.84, 0.36), (1.0, 0.20))
    return np.interp(s, *zip(*points)).astype(F)
