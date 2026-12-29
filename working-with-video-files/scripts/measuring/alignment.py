"""alignment.py -- how two releases of a film fit together.

  compare(a, b, tracks)       -> Comparison by sound, None when the films have nothing in common
  compare(a, b, None)         the same by picture
  speed_name(speed)           "25/23.976"

The order of work: at which speed are pieces of B found in A; which shifts do they have; from where to where
does each shift hold; how large is it exactly. When the speeds differ, times of B are first multiplied by the
speed. Then both films have the same clock, that of A, and only the shift between them is left.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

import numpy as np

from common.media import audio, duration

from .passages import LIKE, SAME_SHIFT, Passage, close_seams, follow_shifts, possible_shifts
from .patterns import (RATE, SLOWEST, STEP, AtSpeed, Finder, Match, PicturePatterns, SoundPatterns,
                       find_pieces, top_of_parabola)

PIECE, SHORTEST_PIECE = 20.0, 3.0   # seconds; a sixth of the film in short films
MOST_PIECES = 240

SPEEDS = np.arange(100 * SLOWEST, 111) / 100    # half a percent away from the right speed is near enough
KNOWN_SPEEDS = {"1": 1.0, "25/23.976": 1001 / 960, "23.976/25": 960 / 1001, "25/24": 25 / 24,
                "24/25": 24 / 25, "24/23.976": 1.001, "23.976/24": 1 / 1.001}
UNNOTICED = 0.05                    # seconds by which a known speed may miss at the end of the film

FINE_RATE = 1000                    # measurements of loudness per second for the exact shift
FINE_SECONDS, FINE_REACH = 8.0, 0.06            # length of a sample; how far from the rough shift to look
FINE_PLACES = 7                     # samples in every passage
SILENT = -50.0                      # dB


# ---------------------------------------------------------------- the result

@dataclass
class Comparison:
    """How B fits A. The passages are in seconds of A."""
    speed: float                    # seconds of A that pass in one second of B
    passages: list[Passage]
    length_a: float
    length_b: float

    def in_b(self, time_a: float, passage: Passage) -> float:
        """The same moment in seconds of B."""
        return (time_a - passage.shift) / self.speed

    def only_in_a(self) -> list[tuple[float, float]]:
        return gaps([(p.start, p.end) for p in self.passages], self.length_a)

    def only_in_b(self) -> list[tuple[float, float]]:
        return gaps([(self.in_b(p.start, p), self.in_b(p.end, p)) for p in self.passages], self.length_b)

    def stay_inside(self) -> None:
        """No passage may begin before a film or end after it."""
        for p in self.passages:
            p.start = max(0.0, p.shift, p.start)
            p.end = min(self.length_a, self.length_b * self.speed + p.shift, p.end)


def gaps(ranges: list[tuple[float, float]], length: float) -> list[tuple[float, float]]:
    """What the ranges leave uncovered between 0 and `length`."""
    result, reached = [], 0.0
    for start, end in [*sorted(ranges), (length, length)]:
        if start - reached > SAME_SHIFT:
            result.append((reached, start))
        reached = max(reached, end)
    return result


# ---------------------------------------------------------------- speed

def rough_speed(pieces_of_b: AtSpeed, finder: Finder, clear: float) -> float:
    """The speed, within half a percent, at which pieces of B are most like places in A.

    Usually it is 1. When the likeness is higher than `clear` there, no other speed is tried."""
    best, best_likeness = 1.0, 0.0
    for speed in sorted(SPEEDS, key=lambda value: abs(value - 1)):
        found = sorted(finder.find(piece)[1] for piece in pieces_of_b(speed))
        likeness = float(np.mean(found[len(found) // 2:]))          # some pieces may be missing from A
        if likeness > best_likeness:
            best, best_likeness = float(speed), likeness
        if speed == 1 and likeness > clear:
            break
    return best


def exact_speed(matches: list[Match], rough: float) -> float:
    """The speed at which most pairs of pieces have the same distance in both films.

    Two pieces from one passage do; pieces from different passages have distances that no speed explains."""
    good = [match for match in matches if match.likeness > LIKE]
    if len(good) < 3:
        return rough
    b, a = np.array([match.time_b for match in good]), np.array([match.time_a for match in good])
    first, second = np.triu_indices(len(good), 1)
    distance_b, distance_a = b[second] - b[first], a[second] - a[first]
    corrections = np.arange(-0.007, 0.007, 1e-5)
    agreement = np.array([np.exp(-((distance_a - distance_b * (1 + correction)) / 0.02) ** 2).sum()
                          for correction in corrections])
    speed = rough * (1 + float(corrections[agreement > 0.995 * agreement.max()].mean()))
    known = min(KNOWN_SPEEDS.values(), key=lambda value: abs(value - speed))
    return known if abs(known / speed - 1) * np.ptp(b) < UNNOTICED else speed


def speed_name(speed: float) -> str:
    """"25/23.976", or a number when it is none of the usual speeds."""
    names = [name for name, known in KNOWN_SPEEDS.items() if abs(known / speed - 1) < 1e-7]
    return names[0] if names else f"{speed:.6f}"


# ---------------------------------------------------------------- exact shift

def loudness_curve(path: str, track: str, start: float, seconds: float) -> np.ndarray:
    """Loudness FINE_RATE times a second, without its slow changes."""
    per_value, count = RATE // FINE_RATE, round(seconds * FINE_RATE)
    samples = np.abs(audio(path, track, max(0.0, start), start + seconds, rate=RATE))
    samples = np.pad(samples, (round(max(0.0, -start) * RATE), count * per_value))[:count * per_value]
    values = np.log10(samples.reshape(count, per_value).mean(1) + 1e-4)
    values = np.convolve(values, np.hanning(12) / np.hanning(12).sum(), "same")
    return values - np.convolve(values, np.ones(201) / 201, "same")


def exact_shift(patterns: SoundPatterns, time_a: float, shift: float, speed: float) -> tuple[float, float]:
    """(shift measured around `time_a`, likeness, at most 1)."""
    track_a, track_b = patterns.tracks
    curve_a = loudness_curve(patterns.a, track_a, time_a - FINE_REACH, FINE_SECONDS + 2 * FINE_REACH)
    curve_b = loudness_curve(patterns.b, track_b, (time_a - shift) / speed, FINE_SECONDS / speed + 0.05)
    on_clock_of_a = np.arange(round(FINE_SECONDS * FINE_RATE)) / speed
    curve_b = np.interp(on_clock_of_a, np.arange(len(curve_b)), curve_b)
    places = np.lib.stride_tricks.sliding_window_view(curve_a, len(curve_b))
    likeness = places @ curve_b / np.sqrt((places ** 2).sum(1) * (curve_b ** 2).sum() + 1e-9)
    best = int(likeness.argmax())
    exact = shift - FINE_REACH + (best + top_of_parabola(likeness, best)) / FINE_RATE
    return exact, float(likeness[best])


def measure_shifts(patterns: SoundPatterns, passages: list[Passage], speed: float) -> None:
    """Replace the shift of every passage by the median of a few exact measurements."""
    for passage in passages:
        room = passage.end - passage.start - FINE_SECONDS
        times = passage.start + room * np.linspace(0.02, 0.98, FINE_PLACES) if room > 0 else [passage.start]
        with ThreadPoolExecutor(4) as pool:
            measured = list(pool.map(lambda time: exact_shift(patterns, time, passage.shift, speed), times))
        good = [shift for shift, likeness in measured if likeness > LIKE]
        if good:
            passage.shift = float(np.median(good))


def is_silent(path: str, track: str, start: float, end: float) -> bool:
    samples = audio(path, track, start, end, rate=RATE)
    return 10 * np.log10((samples ** 2).mean() + 1e-12) < SILENT


# ---------------------------------------------------------------- everything together

def compare(a: str, b: str, tracks: tuple[str, str] | None) -> Comparison | None:
    """Find out how B fits A, by the sound of two tracks or, without tracks, by the picture."""
    patterns = SoundPatterns(a, b, tracks) if tracks else PicturePatterns(a, b)
    length_a, length_b = duration(a), duration(b)
    piece = round(min(PIECE, max(SHORTEST_PIECE, min(length_a, length_b) / 6)) / STEP)
    pattern_a = patterns.whole_a()
    finder = Finder(pattern_a, piece)
    rough = rough_speed(patterns.pieces_of_b(piece), finder, patterns.CLEAR)
    pattern_b = patterns.whole_b(rough)
    matches = find_pieces(pattern_b, finder, MOST_PIECES)
    speed = exact_speed(matches, rough)
    if speed != rough:
        pattern_b = patterns.whole_b(speed)
        matches = [replace(match, time_b=match.time_b * speed / rough) for match in matches]
    shifts = possible_shifts(matches)
    passages = follow_shifts(pattern_a, pattern_b, shifts) if shifts else []
    if not passages:
        return None
    if tracks:
        measure_shifts(patterns, passages, speed)
    close_seams(passages)
    for passage in passages:
        passage.different = [stretch for stretch in passage.different
                             if tracks and not is_silent(a, tracks[0], *stretch)]
    result = Comparison(speed, [p for p in passages if p.end - p.start > SAME_SHIFT], length_a, length_b)
    result.stay_inside()
    return result
