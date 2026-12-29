"""alignment.py -- how far one file is shifted against another, from the moments when something begins.

  beginnings_of_subtitles(starts), rises(level)   the signal of the other file (rises: see sound.py)
  align(starts, signal)                           -> Alignment: speed, and one or more sections with a shift

Only beginnings are compared, never words, so the languages may differ and a transcript or the sound itself
serves as well as subtitles. For every possible shift the starts are laid over the signal, and the shift
under which most of them meet a beginning wins. Three things can differ between two versions of a film:
  a constant shift            one section
  another speed               the usual ratios of film, television and web versions are tried;
                              any other steady drift is found by comparing the shift early and late
  parts cut out or added      the shift jumps, so the file falls into several sections
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .sound import STEP

NEAR = 0.3              # seconds: two beginnings this close may belong together
WINDOW = 40             # subtitles compared on their own when looking for jumps: about 3 minutes of dialogue
CHANGE = 8              # a jump must explain at least this many more subtitles than staying does
CLEAR = 0.25            # confidence from which a position is accepted; accidental ones stay below
# usual ratios of frame rates, by name; the first that is clearly better than the ones before it wins
SPEEDS = {"1": 1.0} | {f"{new}/{old}": new / old for new, old in (
    (25, 23.976), (23.976, 25), (25, 24), (24, 25), (24, 23.976), (23.976, 24),
    (29.97, 25), (25, 29.97), (29.97, 23.976), (23.976, 29.97))}


@dataclass
class Section:
    """Subtitles that need the same correction: new time = old time × speed + shift."""
    first: float            # old start of the first and of the last subtitle, in seconds
    last: float
    shift: float
    confidence: float       # 0…1: how much better this position is than the next best one


@dataclass
class Alignment:
    speed: str              # "1", "25/23.976" or a number such as "1.000400"
    sections: list[Section]


# ---------------------------------------------------------------- one position

def beginnings_of_subtitles(starts: np.ndarray) -> np.ndarray:
    """A signal with a small peak at the start of every subtitle, 0 elsewhere."""
    signal = np.zeros(int((starts.max(initial=0) + 5) / STEP))
    np.add.at(signal, np.round(starts / STEP).astype(int), 1)
    reach = round(NEAR / STEP)
    peak = 1 - np.abs(np.arange(-reach, reach + 1)) / (reach + 1)
    return np.convolve(signal, peak, "same").clip(0, 1)


def best_position(starts: np.ndarray, signal: np.ndarray) -> tuple[float, float, float]:
    """(shift, score, confidence). One Fourier transform gives the score of every shift at once."""
    size = 2 ** int(np.ceil(np.log2(2 * max(starts.max() / STEP + 2, len(signal)))))
    ones = np.zeros(size)
    np.add.at(ones, np.round(starts / STEP).astype(int), 1)
    scores = np.fft.irfft(np.conj(np.fft.rfft(ones)) * np.fft.rfft(signal - signal.mean(), size), size)
    shifts = np.arange(size)
    shifts[shifts > size // 2] -= size                      # the second half of the result means "earlier"
    best = scores.argmax()
    elsewhere = scores[np.abs(shifts - shifts[best]) * STEP > 2].max()
    confidence = 1 - elsewhere / max(scores[best], 1e-9)
    return float(shifts[best] * STEP), float(scores[best]), float(max(0, confidence))


def best_speed(starts: np.ndarray, signal: np.ndarray) -> str:
    winner, winner_score = "1", 0.0
    for name, ratio in SPEEDS.items():
        _, score, _ = best_position(starts * ratio, signal)
        if score > 1.1 * winner_score:
            winner, winner_score = name, score
    return winner


# ---------------------------------------------------------------- jumps and drift

def windows(starts: np.ndarray) -> list[np.ndarray]:
    """Overlapping stretches of WINDOW subtitles; a short file is a single stretch."""
    first = range(0, max(1, len(starts) - WINDOW // 2), WINDOW // 2)
    return [starts[i:i + WINDOW] for i in first]


def follow(starts: np.ndarray, signal: np.ndarray, shifts: list[float]) -> np.ndarray:
    """Number of the shift that each subtitle follows.

    The best path from the first subtitle to the last: every agreement counts for a shift and every change
    costs CHANGE, so a few subtitles that happen to fit elsewhere do not cause a jump."""
    places = np.round((starts + np.array(shifts)[:, None]) / STEP).astype(int)
    inside = (places >= 0) & (places < len(signal))
    agreement = np.where(inside, signal[places.clip(0, len(signal) - 1)], 0) - signal.mean()
    agreement /= max(agreement.max(axis=0).mean(), 1e-9)    # 1 = a typical subtitle that fits
    total = agreement[:, 0].copy()
    origins = []                                            # from which shift each one was reached
    for column in agreement.T[1:]:
        leader = int(total.argmax())
        stays = total >= total[leader] - CHANGE
        origins.append(np.where(stays, np.arange(len(shifts)), leader))
        total = np.where(stays, total, total[leader] - CHANGE) + column
    path = [int(total.argmax())]
    for origin in reversed(origins):
        path.append(int(origin[path[-1]]))
    return np.array(path[::-1])


def in_longest_pause(starts: np.ndarray, border: int) -> int:
    """Films are cut between scenes, so the border moves to the longest pause within three subtitles."""
    nearby = range(max(1, border - 3), min(len(starts), border + 4))
    return max(nearby, key=lambda i: starts[i] - starts[i - 1] - 0.5 * abs(i - border))


def find_sections(starts: np.ndarray, signal: np.ndarray) -> list[Section]:
    """One section, or several when the shift jumps because parts were cut out or added."""
    shift, _, confidence = best_position(starts, signal)
    shifts = [shift]
    for window in windows(starts):
        local, _, local_confidence = best_position(window, signal)
        if local_confidence >= CLEAR and min(abs(local - known) for known in shifts) > 1:
            shifts.append(local)
    path = follow(starts, signal, shifts)
    jumps = sorted({in_longest_pause(starts, i) for i in np.flatnonzero(np.diff(path)) + 1})
    sections: list[Section] = []
    first = 0
    for end in [*jumps, len(starts)]:
        local, _, local_confidence = best_position(starts[first:end], signal)
        certain = local_confidence >= CLEAR and abs(local - shifts[path[(first + end) // 2]]) < 1
        if sections and (not certain or abs(local - sections[-1].shift) < NEAR):
            sections[-1].last = starts[end - 1]             # no certain change: it goes on as before
        elif certain:
            sections.append(Section(starts[first], starts[end - 1], local, local_confidence))
        else:
            continue                                        # an uncertain beginning joins what follows
        first = end
    return sections if len(sections) > 1 else [Section(starts[0], starts[-1], shift, confidence)]


def drift(starts: np.ndarray, signal: np.ndarray, shift: float) -> float:
    """How much the shift grows per second; 0 when it stays the same from the beginning to the end."""
    local = [(window.mean(), best_position(window, signal)[0]) for window in windows(starts)]
    local = np.array([(time, value) for time, value in local if abs(value - shift) < 3])
    if len(local) < 4:
        return 0.0
    times, values = local.T
    first, second = np.triu_indices(len(times), k=1)
    slope = np.median((values[second] - values[first]) / (times[second] - times[first]))
    line = values - slope * times
    scatter, scatter_around_line = (np.median(np.abs(v - np.median(v))) for v in (values, line))
    is_drift = abs(slope) * (starts[-1] - starts[0]) > NEAR and scatter_around_line < scatter / 2
    return float(slope) if is_drift else 0.0


def align(starts: np.ndarray, signal: np.ndarray) -> Alignment:
    """What has to be done to the subtitles so that they agree with the signal."""
    speed = best_speed(starts, signal)
    ratio = SPEEDS[speed]
    sections = find_sections(starts * ratio, signal)
    slope = drift(starts * ratio, signal, sections[0].shift) if len(sections) == 1 else 0.0
    if slope:
        ratio *= 1 + slope
        speed = f"{ratio:.6f}"
        sections = find_sections(starts * ratio, signal)
    for section in sections:
        section.first, section.last = section.first / ratio, section.last / ratio
    return Alignment(speed, sections)
