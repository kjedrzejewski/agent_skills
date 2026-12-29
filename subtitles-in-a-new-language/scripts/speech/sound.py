"""sound.py -- loudness of a recording over time: where it is quiet, where something begins.

  sound_level(samples)                    loudness in the band of the voice, one value every STEP seconds
  rises(level)                            high where the sound suddenly grows, as at the start of a sentence
  cut_when_quiet(level, start, end, …)    borders of pieces that do not cut through a word
"""
from __future__ import annotations

import numpy as np

from common.speech import RATE

STEP = 0.02                 # seconds between two values of the level
VOICE = (300, 3400)         # hertz: the band of a telephone, enough to follow speech, without deep rumble
SILENT = 1e-10              # power of absolute silence, so that its logarithm exists (-100 dB)


def sound_level(samples: np.ndarray) -> np.ndarray:
    """Loudness of the band of the voice for every STEP of the recording, in dB (0 = the loudest possible)."""
    hop = round(RATE * STEP)
    size = 2 * hop
    frequencies = np.fft.rfftfreq(size, 1 / RATE)
    band = (frequencies >= VOICE[0]) & (frequencies <= VOICE[1])
    window = np.hanning(size)
    scale = 2 / (window ** 2).sum() / size                  # from the spectrum to the power of the signal
    padded = np.concatenate([samples, np.zeros(size, samples.dtype)])
    power = []
    for first in range(0, len(samples) // hop, 10000):      # in portions: a long film would need gigabytes
        starts = np.arange(first, min(first + 10000, len(samples) // hop)) * hop
        pieces = padded[starts[:, None] + np.arange(size)] * window
        power.append((np.abs(np.fft.rfft(pieces, axis=1)[:, band]) ** 2).sum(axis=1) * scale)
    return 10 * np.log10(np.concatenate(power or [np.zeros(1)]) + SILENT)


def rises(level: np.ndarray, width: float = 0.3) -> np.ndarray:
    """0…1 for every STEP: how much louder the next `width` seconds are than the previous ones.

    Speech begins with such a rise, also over music, so the rises show where sentences start."""
    count = round(width / STEP)
    total = np.concatenate([[0], np.cumsum(level)])
    now = np.arange(len(level))
    after = total[np.minimum(now + count, len(level))] - total[now]
    before = total[now] - total[np.maximum(now - count, 0)]
    growth = np.maximum(0, after - before)
    return np.clip(growth / max(np.percentile(growth, 98), 1e-9), 0, 1)


def quietest(level: np.ndarray, start: float, end: float) -> float:
    """The quietest moment between two times. A lasting silence is cut as near to its middle as possible."""
    count = round(0.5 / STEP)
    smooth = np.convolve(level, np.ones(count) / count, "same")
    first, last = int(start / STEP), max(int(start / STEP) + 1, int(end / STEP))
    stretch = smooth[first:last]
    quiet = np.flatnonzero(stretch <= stretch.min() + 1)
    middle = quiet[np.abs(quiet - len(stretch) / 2).argmin()]
    return float((first + middle) * STEP)


def cut_when_quiet(level: np.ndarray, start: float, end: float,
                   length: float, reach: float) -> list[float]:
    """Borders that divide start…end into pieces of `length` ± `reach` seconds, each at a quiet moment."""
    borders = [start]
    while end - borders[-1] > length + reach:
        borders.append(quietest(level, borders[-1] + length - reach, borders[-1] + length + reach))
    return [*borders, end]
