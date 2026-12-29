"""patterns.py -- sound or picture as a pattern, and a way to find a piece of it in another film.

  SoundPatterns(a, b, tracks), PicturePatterns(a, b)    patterns of two films, the second at any speed
  Finder(pattern, length).find(piece)                   -> (place, likeness): where is this piece?
  find_pieces(pattern, finder, most)                    -> [Match], for pieces from the whole film

A pattern has one row for every STEP. For sound a row holds the level of 12 frequency bands, compared with the
second around it, so it survives another codec, another volume and another speed. For the picture it holds the
distribution of light and dark.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from common.media import audio, duration
from common.system import Progress

from .repeats import look

STEP = 0.02                         # seconds between two rows
RATE = 8000                         # samples per second; speech and most effects are below 4000 Hz
SPECTRUM = 512                      # samples in one measurement (64 ms)
BANDS = np.geomspace(100, 3800, 13)             # limits of the 12 frequency bands in Hz
AROUND = 1.0                        # seconds; a level counts in comparison with this much sound around it
PART = 600                          # seconds of sound read at once, to save memory
SLOWEST = 0.9                       # the lowest speed that is tried
FEW = 8                             # pieces that are enough to find out the speed

AtSpeed = Callable[[float], list[np.ndarray]]       # speed -> patterns of a few pieces of B


# ---------------------------------------------------------------- sound

def band_power(samples: np.ndarray, moments: np.ndarray) -> np.ndarray:
    """Strength of each frequency band at the given moments (seconds from the first sample)."""
    window = np.hanning(SPECTRUM).astype(np.float32)
    limits = np.round(BANDS / RATE * SPECTRUM).astype(int)
    samples = np.pad(samples, (SPECTRUM // 2, 2 * SPECTRUM))        # a moment is the middle of a measurement
    firsts = np.minimum(np.round(moments * RATE).astype(int), len(samples) - SPECTRUM)
    rows = []
    for some in np.array_split(firsts, len(firsts) // 5000 + 1):        # not too many at once, to save memory
        spectrum = np.abs(np.fft.rfft(samples[some[:, None] + np.arange(SPECTRUM)] * window, axis=1)) ** 2
        rows.append(np.add.reduceat(spectrum[:, :limits[-1]], limits[:-1], axis=1))
    return np.concatenate(rows)


def pattern_from(power: np.ndarray) -> np.ndarray:
    """Levels compared with the second around them."""
    level = np.log10(power + power.mean() * 1e-4 + 1e-12)
    return (level - moving_average(level, round(AROUND / STEP) | 1)).astype(np.float32)


def moving_average(rows: np.ndarray, width: int) -> np.ndarray:
    """Average of `width` rows around each row; `width` is odd."""
    padded = np.pad(rows, ((width // 2 + 1, width // 2), (0, 0)), "edge")
    sums = np.cumsum(padded, axis=0, dtype=np.float64)
    return (sums[width:] - sums[:-width]) / width


def sound_pattern(path: str, track: str, speed: float = 1.0) -> np.ndarray:
    """The whole track. One row stands for STEP seconds of film A, which are STEP / `speed` seconds here."""
    moments = np.arange(0, duration(path) * speed, STEP) / speed
    rows = []
    for part in np.array_split(moments, max(1, round(moments[-1] / PART))):
        start = max(0.0, part[0] - 0.1)
        rows.append(band_power(audio(path, track, start, part[-1] + 0.1, rate=RATE), part - start))
    return pattern_from(np.concatenate(rows))


class SoundPatterns:
    """Patterns made from the sound of films A and B."""
    CLEAR = 0.8                     # likeness at an equal speed after which no other speed needs to be tried

    def __init__(self, a: str, b: str, tracks: tuple[str, str]):
        self.a, self.b, self.tracks = a, b, tracks

    def whole_a(self) -> np.ndarray:
        return sound_pattern(self.a, self.tracks[0])

    def whole_b(self, speed: float) -> np.ndarray:
        return sound_pattern(self.b, self.tracks[1], speed)

    def pieces_of_b(self, length: int) -> AtSpeed:
        """A few pieces, `length` rows each, at any speed. The sound itself is read only once."""
        seconds = length * STEP / SLOWEST
        starts = np.linspace(0, max(0.0, duration(self.b) - seconds), FEW)
        samples = [audio(self.b, self.tracks[1], start, start + seconds + 0.1, rate=RATE) for start in starts]
        moments = np.arange(length) * STEP
        return lambda speed: [pattern_from(band_power(piece, moments / speed)) for piece in samples]


# ---------------------------------------------------------------- picture

def picture_pattern(path: str, speed: float = 1.0) -> np.ndarray:
    """Tiny pictures (see repeats.look) with neighbouring columns averaged."""
    pictures = look(path, STEP / speed).pictures
    return pictures.reshape(len(pictures), -1, 2).mean(2)


class PicturePatterns:
    """Patterns made from the picture of films A and B."""
    CLEAR = 1.0                     # shots look alike at a slightly wrong speed, too, so all speeds are tried

    def __init__(self, a: str, b: str):
        self.a, self.b = a, b

    def whole_a(self) -> np.ndarray:
        return picture_pattern(self.a)

    def whole_b(self, speed: float) -> np.ndarray:
        return picture_pattern(self.b, speed)

    def pieces_of_b(self, length: int) -> AtSpeed:
        """A few pieces, `length` rows each, at any speed."""
        def pieces(speed: float) -> list[np.ndarray]:
            pattern = self.whole_b(speed)
            starts = np.linspace(0, max(0, len(pattern) - length), FEW).astype(int)
            return [pattern[start:start + length] for start in starts]
        return pieces


# ---------------------------------------------------------------- finding pieces

class Finder:
    """Looks for a piece in a whole pattern. A Fourier transform compares it with every place at once."""

    def __init__(self, pattern: np.ndarray, length: int):
        self.length = length
        self.size = 2 ** int(np.ceil(np.log2(len(pattern) + length)))
        self.transform = np.fft.rfft(pattern, self.size, axis=0)
        sums = np.append(0, np.cumsum((pattern.astype(np.float64) ** 2).sum(1)))
        ends = np.minimum(np.arange(len(pattern)) + length, len(pattern))
        usual = sums[-1] / len(pattern) * length
        self.energy = np.maximum(sums[ends] - sums[:-1], 0.01 * usual + 1e-9)   # silence resembles nothing

    def find(self, piece: np.ndarray) -> tuple[float, float]:
        """(place, exact to a part of a row; likeness, at most 1)."""
        product = (self.transform * np.conj(np.fft.rfft(piece, self.size, axis=0))).sum(1)
        likeness = np.fft.irfft(product, self.size)[:len(self.energy)]
        likeness = likeness / np.sqrt(self.energy * max(float((piece ** 2).sum()), 1e-9))
        best = int(likeness.argmax())
        return best + top_of_parabola(likeness, best), float(likeness[best])


def top_of_parabola(values: np.ndarray, best: int) -> float:
    """How far the real maximum lies from the highest measured value, from −0.5 to 0.5."""
    if not 0 < best < len(values) - 1:
        return 0.0
    left, middle, right = values[best - 1:best + 2]
    return float(0.5 * (left - right) / min(left - 2 * middle + right, -1e-9))


@dataclass(frozen=True)
class Match:
    """The middle of a piece of B and the most similar place in A, both in seconds on the clock of A."""
    time_b: float
    time_a: float
    likeness: float

    @property
    def shift(self) -> float:
        return self.time_a - self.time_b


def find_pieces(pattern_b: np.ndarray, finder: Finder, most: int) -> list[Match]:
    """Look for at most `most` pieces, evenly spread over B, overlapping by half if that is not too many."""
    last = max(0, len(pattern_b) - finder.length)
    count = min(most, 2 * last // finder.length + 1)
    progress, result = Progress("comparing", count), []
    middle = finder.length / 2
    for i, start in enumerate(np.linspace(0, last, count).astype(int)):
        place, likeness = finder.find(pattern_b[start:start + finder.length])
        result.append(Match((start + middle) * STEP, (place + middle) * STEP, likeness))
        progress.update(i + 1)
    return result
