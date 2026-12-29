"""pitch.py -- how high the voice is in every cue: F0, the fundamental frequency.

Every 10 ms a short frame of the sound is compared with itself shifted in time (autocorrelation). A voice
repeats itself after one period, so the shift at which it agrees best with itself gives the pitch. The result
of a cue is the median of its frames, which a few wrong frames cannot move.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterator

import numpy as np

from common.media import audio
from common.system import Progress

RATE = 16000                # samples per second
BAND = (70, 900)            # Hz; holds the first harmonics of every voice and keeps out most noise and music
LOWEST, HIGHEST = 75, 400   # Hz; from a deep male voice to a child
FRAME = RATE // 20          # samples (50 ms): several periods of the lowest voice
STEP = RATE // 100          # samples (10 ms)
QUIET = 0.3                 # frames below this part of the average loudness of the cue are skipped
REGULAR = 0.55              # how well a frame has to repeat itself to count as a voice (1 = perfectly)
FEWEST_FRAMES = 10          # with fewer voiced frames than this the result would be chance
LONGEST_READ = 600          # s of sound held in memory at once


def _band_pass(samples: np.ndarray) -> np.ndarray:
    """Keep only the frequencies of BAND."""
    spectrum = np.fft.rfft(samples)
    frequencies = np.fft.rfftfreq(len(samples), 1 / RATE)
    spectrum[(frequencies < BAND[0]) | (frequencies > BAND[1])] = 0
    return np.fft.irfft(spectrum, len(samples))


def voice_pitch(samples: np.ndarray) -> int | None:
    """Median pitch in Hz of a piece of sound, or None when there is too little voice in it.

    The best shift has to be a real peak inside the range. Without this condition noise and music, whose
    agreement only rises towards one end of the range, would be measured as very high or very low voices."""
    if len(samples) < FRAME + STEP:
        return None
    clean = _band_pass(samples)
    frames = np.lib.stride_tricks.sliding_window_view(clean, FRAME)[::STEP] * np.hanning(FRAME)
    loudness = np.sqrt((frames ** 2).mean(axis=1))
    frames = frames[loudness > max(QUIET * np.sqrt((clean ** 2).mean()), 1e-6)]
    if not len(frames):
        return None
    agreement = np.fft.irfft(np.abs(np.fft.rfft(frames, 2 * FRAME)) ** 2)[:, :FRAME]
    agreement /= agreement[:, :1]
    shortest, longest = RATE // HIGHEST, RATE // LOWEST
    shift = shortest + agreement[:, shortest:longest].argmax(axis=1)
    row = np.arange(len(frames))
    peak = agreement[row, shift]
    is_voice = ((shift > shortest) & (shift < longest - 1) & (peak > REGULAR)
                & (peak >= agreement[row, shift - 1]) & (peak >= agreement[row, shift + 1]))
    if is_voice.sum() < FEWEST_FRAMES:
        return None
    return round(float(np.median(RATE / shift[is_voice])))


def _groups(cues: list[dict]) -> Iterator[list[dict]]:
    """Neighbouring cues whose sound is read in one go."""
    group: list[dict] = []
    for cue in cues:
        if group and cue["end"] - group[0]["start"] > LONGEST_READ:
            yield group
            group = []
        group.append(cue)
    if group:
        yield group


def measure(film: str | Path, track: str, cues: list[dict]) -> dict[int, int]:
    """Pitch of the voice by cue number. Cues without enough voice are left out."""
    result: dict[int, int] = {}
    progress = Progress("pitch", len(cues))
    done = 0
    for group in _groups(sorted(cues, key=lambda cue: cue["start"])):
        begin = group[0]["start"]
        samples = audio(film, track, begin, max(cue["end"] for cue in group), RATE)
        for cue in group:
            pitch = voice_pitch(samples[int((cue["start"] - begin) * RATE):int((cue["end"] - begin) * RATE)])
            if pitch:
                result[cue["n"]] = pitch
        done += len(group)
        progress.update(done)
    return result
