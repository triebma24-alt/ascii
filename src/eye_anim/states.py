"""Bewegung: Stimmungen, Blinzeln, Blick und Pupille. Kennt keine Zeichen."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

Range = tuple[float, float]


@dataclass
class Pose:
    """Vollständiger Zustand des Auges für genau ein Bild."""

    gaze_x: float = 0.0  # -1 links .. +1 rechts
    gaze_y: float = 0.0  # -1 oben .. +1 unten
    upper_lid: float = 0.0  # <0 aufgerissen, 0 offen, 1 geschlossen
    lower_lid: float = 0.0
    pupil: float = 0.4  # 0 eng .. 1 weit
    brow: float = 0.0  # >0 angehoben
    bag: float = 0.3  # Ausprägung des Tränensacks
    glint_x: float = 0.0  # zusätzlicher Versatz der Glanzlichter
    glint_y: float = 0.0


@dataclass(frozen=True)
class Mood:
    name: str
    lid: float
    squint: float
    brow: float
    bag: float
    pupil: float
    blink_every: Range  # Sekunden zwischen zwei Lidschlägen
    blink_time: float  # Dauer eines Lidschlags in Sekunden
    half_blink: float  # Wahrscheinlichkeit für einen Halblidschluss
    double_blink: float
    gaze_range: float
    fixate: Range  # Sekunden pro Blickziel
    speed: float  # Tempo der Blicksprünge
    tremor: float


MOODS: dict[str, Mood] = {
    m.name: m
    for m in (
        Mood("ruhig", 0.06, 0.0, 0.0, 0.3, 0.42, (2.8, 5.5), 0.30, 0.15, 0.10,
             0.55, (1.4, 3.4), 16.0, 0.006),
        Mood("wachsam", -0.13, -0.06, 0.35, 0.2, 0.62, (4.0, 8.0), 0.22, 0.05, 0.12,
             0.95, (0.45, 1.3), 30.0, 0.012),
        Mood("müde", 0.42, 0.10, -0.2, 0.95, 0.30, (1.6, 3.6), 0.75, 0.45, 0.20,
             0.35, (2.2, 4.8), 6.0, 0.004),
        Mood("neugierig", -0.05, 0.05, 0.75, 0.25, 0.78, (2.4, 5.0), 0.26, 0.10, 0.30,
             1.0, (0.7, 1.9), 20.0, 0.008),
    )
}

DIAGONAL = math.sqrt(0.5)
GAZE_TARGETS = (
    (0.0, 0.0), (0.0, 0.0), (0.0, 0.0),
    (-1.0, 0.0), (1.0, 0.0), (0.0, -1.0), (0.0, 1.0),
    (-DIAGONAL, -DIAGONAL), (DIAGONAL, -DIAGONAL),
    (-DIAGONAL, DIAGONAL), (DIAGONAL, DIAGONAL),
)
MANUAL_HOLD = 2.5  # Sekunden, bis der Blick nach Tastendruck wieder frei wandert


def clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def _smooth(t: float) -> float:
    t = clamp(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def blink_curve(phase: float) -> float:
    """Lidschluss 0..1 über die Phase 0..1: schnell zu, kurz halten, langsamer auf."""
    if phase <= 0.0 or phase >= 1.0:
        return 0.0
    if phase < 0.3:
        return _smooth(phase / 0.3)
    if phase < 0.42:
        return 1.0
    return 1.0 - _smooth((phase - 0.42) / 0.58)


class Animator:
    """Erzeugt aus Zeit, Stimmung und Eingaben eine Folge von Posen."""

    def __init__(self, mood: str = "ruhig", seed: int | None = None) -> None:
        self.rng = random.Random(seed)
        self.mood = MOODS[mood]
        self.light = 0.5  # Umgebungslicht 0..1
        self.time = 0.0
        self._target = (0.0, 0.0)
        self._micro = (0.0, 0.0)
        self._next_gaze = 1.2
        self._next_micro = 0.4
        self._next_blink = 1.5
        self._blink_phase: float | None = None
        self._blink_depth = 1.0
        self._blink_again = False
        self._gaze = [0.0, 0.0]
        self._lid = self.mood.lid
        self._squint = self.mood.squint
        self._brow = self.mood.brow
        self._bag = self.mood.bag
        self._pupil = self.mood.pupil

    # --- Eingaben -------------------------------------------------------

    def set_mood(self, name: str) -> None:
        self.mood = MOODS[name]
        self._next_gaze = min(self._next_gaze, self.time + 0.4)
        self._schedule_blink()

    def next_mood(self) -> None:
        names = list(MOODS)
        self.set_mood(names[(names.index(self.mood.name) + 1) % len(names)])

    def blink(self, depth: float = 1.0) -> None:
        if self._blink_phase is None:
            self._blink_phase = 0.0
            self._blink_depth = depth

    def look(self, dx: float, dy: float) -> None:
        """Verschiebt das Blickziel; zwei Richtungen ergeben eine Diagonale."""
        x = clamp(self._target[0] + dx, -1.0, 1.0)
        y = clamp(self._target[1] + dy, -1.0, 1.0)
        self._target = (x, y)
        self._next_gaze = self.time + MANUAL_HOLD

    def look_at(self, x: float, y: float) -> None:
        """Setzt das Blickziel direkt, z. B. auf den Mauszeiger; hält es kurz fest."""
        self._target = (clamp(x, -1.0, 1.0), clamp(y, -1.0, 1.0))
        self._next_gaze = max(self._next_gaze, self.time + 0.5)

    def center(self) -> None:
        self._target = (0.0, 0.0)
        self._next_gaze = self.time + MANUAL_HOLD

    def change_light(self, delta: float) -> None:
        self.light = clamp(self.light + delta, 0.0, 1.0)

    # --- Simulation -----------------------------------------------------

    def update(self, dt: float) -> Pose:
        self.time += dt
        self._update_gaze(dt)
        closing = self._update_blink(dt)
        mood = self.mood

        slow = 1 - math.exp(-dt * 4)
        self._lid += (mood.lid - self._lid) * slow
        self._squint += (mood.squint - self._squint) * slow
        self._brow += (mood.brow - self._brow) * slow
        self._bag += (mood.bag - self._bag) * slow

        # Licht verengt schnell, Dunkelheit weitet langsam; dazu leichtes Atmen.
        wanted = clamp(mood.pupil + (0.5 - self.light) * 1.1, 0.0, 1.0)
        rate = 7.0 if wanted < self._pupil else 2.2
        self._pupil += (wanted - self._pupil) * (1 - math.exp(-dt * rate))
        hippus = 0.03 * math.sin(self.time * 1.7) + 0.015 * math.sin(self.time * 4.1)

        gx, gy = self._gaze
        t = self.time
        jitter_x = mood.tremor * (math.sin(t * 41) + math.sin(t * 67 + 1)) + self._micro[0]
        jitter_y = mood.tremor * (math.sin(t * 47 + 2) + math.sin(t * 73)) + self._micro[1]

        # Das Oberlid folgt dem vertikalen Blick.
        resting = self._lid + gy * (0.24 if gy > 0 else 0.12)
        upper = resting + (1.0 - resting) * closing
        lower = self._squint + (1.0 - self._squint) * closing
        return Pose(
            gaze_x=clamp(gx + jitter_x, -1.0, 1.0),
            # Bellsches Phänomen: beim Lidschluss dreht das Auge leicht weg.
            gaze_y=clamp(gy + jitter_y + 0.18 * closing, -1.0, 1.0),
            upper_lid=clamp(upper, -0.25, 1.0),
            lower_lid=clamp(lower, -0.25, 1.0),
            pupil=clamp(self._pupil + hippus, 0.0, 1.0),
            brow=self._brow - 0.25 * closing,
            bag=self._bag,
            glint_x=-0.03 * closing,
            glint_y=0.10 * closing,
        )

    def _update_gaze(self, dt: float) -> None:
        rng, mood = self.rng, self.mood
        if self.time >= self._next_gaze:
            x, y = rng.choice(GAZE_TARGETS)
            reach = mood.gaze_range * rng.uniform(0.65, 1.0)
            new = (x * reach, y * reach)
            jump = math.dist(new, self._target)
            self._target = new
            self._next_gaze = self.time + rng.uniform(*mood.fixate)
            # Große Blicksprünge werden oft von einem Lidschlag begleitet.
            if jump > 1.0 and rng.random() < 0.35:
                self.blink(rng.uniform(0.6, 1.0))
        if self.time >= self._next_micro:
            size = mood.tremor * 3
            self._micro = (rng.uniform(-size, size), rng.uniform(-size, size))
            self._next_micro = self.time + rng.uniform(0.25, 0.9)
        k = 1 - math.exp(-dt * mood.speed)
        self._gaze[0] += (self._target[0] - self._gaze[0]) * k
        self._gaze[1] += (self._target[1] - self._gaze[1]) * k

    def _schedule_blink(self) -> None:
        self._next_blink = self.time + self.rng.uniform(*self.mood.blink_every)

    def _update_blink(self, dt: float) -> float:
        rng, mood = self.rng, self.mood
        if self._blink_phase is None:
            if self.time < self._next_blink:
                return 0.0
            self.blink(rng.uniform(0.45, 0.65) if rng.random() < mood.half_blink else 1.0)
            self._blink_again = rng.random() < mood.double_blink
        self._blink_phase += dt / mood.blink_time
        if self._blink_phase >= 1.0:
            self._blink_phase = None
            self._schedule_blink()
            if self._blink_again:
                self._blink_again = False
                self._next_blink = self.time + 0.12
            return 0.0
        return blink_curve(self._blink_phase) * self._blink_depth
