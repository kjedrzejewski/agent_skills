"""repeats.py -- the same scene in two films.

  look(film, step)                    -> Look: a tiny picture for every `step` seconds
  repeated_runs(strip, film, step)    -> [Run]: stretches of the strip that the film has as well

Tiny pictures are compared by their distribution of light and dark, so another quality or brightness does not
matter. The rows with subtitles and with the logos of channels are left out. One equal picture proves little,
but in a repeated scene the pictures stay equal, frame after frame, at the same distance in time.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .shots import TINY_MIDDLE, measure_film

SAME_PICTURE = 0.96                 # correlation of tiny pictures: at least this in every frame…
SAME_SCENE = 0.967                  # …and this on average; the same shot gives 0.97 to 1, a similar one 0.9
FLAT = 2.5                          # brightness; pictures with less contrast (black, fog) prove nothing
SHORTEST = 0.4                      # seconds
SHORT_BREAK = 1.0                   # seconds; a black pause or a caption inside a repeated scene


# ---------------------------------------------------------------- tiny pictures

@dataclass
class Look:
    """A film as tiny pictures at even intervals, ready for comparing by multiplication."""
    times: np.ndarray               # time of the frame that is visible at each interval
    pictures: np.ndarray            # one row per interval: brightness with average 0 and length 1

    def between(self, start: float, end: float) -> Look:
        chosen = (self.times >= start) & (self.times < end)
        return Look(self.times[chosen], self.pictures[chosen])


def look(path: str, step: float) -> Look:
    """Even intervals make films comparable that have another or a variable frame rate."""
    measured = measure_film(path)
    moments = np.arange(measured.times[0], measured.times[-1] + step / 2, step) + 1e-3      # MKV rounds times
    visible = np.searchsorted(measured.times, moments) - 1
    pictures = measured.tiny[visible, TINY_MIDDLE].reshape(len(visible), -1).astype(np.float32)
    pictures -= pictures.mean(1, keepdims=True)
    contrast = pictures.std(1, keepdims=True)
    pictures *= (contrast > FLAT) / np.maximum(contrast * pictures.shape[1] ** 0.5, 1e-6)
    return Look(measured.times[visible], pictures)


# ---------------------------------------------------------------- equal stretches

@dataclass
class Run:
    """Consecutive pictures of a strip that equal consecutive pictures of a film."""
    strip: int                      # number of the first picture in the strip
    film: int                       # number of the first picture in the film
    count: int
    likeness: float                 # by how much the correlations exceed SAME_PICTURE, added up

    @property
    def end(self) -> int:
        return self.strip + self.count


def equal_runs(strip: Look, film: Look, shortest: int) -> list[Run]:
    """All runs of at least `shortest` pictures, found in one pass over the strip."""
    found = []
    size = len(film.pictures)
    count, likeness = np.zeros(size), np.zeros(size)        # of the run that ends at each place of the film
    for i in range(len(strip.pictures) + 1):
        count, likeness = np.append(0, count), np.append(0, likeness)       # one place later in both
        gain = np.full(size + 1, -1.0)
        if i < len(strip.pictures):
            gain[:-1] = film.pictures @ strip.pictures[i] - SAME_PICTURE
        for j in np.flatnonzero((count >= shortest) & (gain <= 0)):
            found.append(Run(i - int(count[j]), int(j - count[j]), int(count[j]), float(likeness[j])))
        count, likeness = np.where(gain > 0, (count + 1, likeness + gain), 0)[:, :-1]
    return found


def repeated_runs(strip: Look, film: Look, step: float) -> list[Run]:
    """The best run for every part of the strip; pieces divided by a short break are joined.

    A still or slow picture equals itself at many distances in time. At the right one it is the most alike,
    and for the longest time."""
    chosen: list[Run] = []
    for run in sorted(equal_runs(strip, film, round(SHORTEST / step)), key=lambda run: -run.likeness):
        free = all(run.end <= other.strip or run.strip >= other.end for other in chosen)
        if free and run.likeness / run.count + SAME_PICTURE >= SAME_SCENE:
            chosen.append(run)
    joined: list[Run] = []
    for run in sorted(chosen, key=lambda run: run.strip):
        last = joined[-1] if joined else None
        same_distance = last is not None and run.film - last.film == run.strip - last.strip
        if same_distance and run.strip - last.end <= SHORT_BREAK / step:
            last.count = run.end - last.strip
        else:
            joined.append(run)
    return joined
