"""sound.py -- audio tracks and how loud they are.

  audio_track(film, "0:a:1"), track_label(track)    choosing and naming a track
  loudness(film, track)                             -> Loudness of the whole track, as broadcasters measure it
  levels(film, track, start, end, step)             level from moment to moment, in dB
  silence_limit(levels)                             what counts as silence in this very sound
"""
from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from common.languages import find_language
from common.media import audio, duration, streams, tool
from common.system import Progress, fail

SILENT = -70.0                      # LUFS; the scale of the EBU R128 standard ends here
NOTHING = -120.0                    # dB; stands for the peak of a track with nothing on it
RATE = 16000                        # samples per second for levels
PART = 600                          # seconds of sound read at once, to save memory

QUIETEST_PART = 1                   # percent of the sound that show how loud silence is here (room noise)…
ABOVE_THE_FLOOR = 6.0               # …and what is up to this many dB louder still counts as silence…
BELOW_THE_LOUD = 20.0               # …if it is at least this many dB quieter than the loudest 5%
QUIETEST_FLOOR = -60.0              # dB; below this everything is silence


# ---------------------------------------------------------------- tracks

def language_name(tag: str) -> str:
    """"ger" and "de" -> "German"; a code outside the language table stays as it is, "und" gives nothing."""
    known = find_language(tag)
    return known.name if known else "" if tag == "und" else tag


def track_label(stream: dict) -> str:
    """Language and title of a track, for example "German, director's commentary"."""
    tags = stream.get("tags", {})
    parts = (language_name(tags.get("language", "und")), tags.get("title", ""))
    return ", ".join(part for part in parts if part)


def audio_track(path: str | Path, name: str) -> dict:
    """The description of the track "0:a:1" (the second audio track); a wrong name stops with a list."""
    tracks = streams(path, "audio")
    match = re.fullmatch(r"(?:0:)?a:(\d+)", name)
    if match and int(match[1]) < len(tracks):
        return tracks[int(match[1])]
    if not tracks:
        fail(f"No sound in the file: {path}")
    known = ", ".join(f"0:a:{i} {track_label(track)}".strip() for i, track in enumerate(tracks))
    fail(f"There is no audio track {name} in {path}. The file has: {known}", 2)


# ---------------------------------------------------------------- loudness of a track

def messages_of_ffmpeg(arguments: list, seconds: float, label: str) -> str:
    """What ffmpeg says while it reads `seconds` of sound; filters that measure report their result there."""
    command = [tool("ffmpeg"), "-hide_banner", "-nostdin", "-nostats", "-progress", "pipe:1",
               *map(str, arguments)]
    progress = Progress(label, seconds)
    with tempfile.TemporaryFile() as messages:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=messages, text=True)
        try:
            for line in process.stdout:
                done = re.match(r"out_time_us=(\d+)", line)
                if done:
                    progress.update(int(done[1]) / 1e6)
            failed = process.wait()
        except BaseException:                   # also Ctrl-C: leave no ffmpeg working on its own
            process.kill()
            raise
        messages.seek(0)
        text = messages.read().decode("utf-8", "replace")
    if failed:
        fail(f"FAILED: {' '.join(command)[:400]}\n{text.strip()[-1500:]}")
    return text


@dataclass(frozen=True)
class Loudness:
    average: float                  # LUFS over the whole track, without its quiet passages
    range: float                    # LU between quiet and loud passages
    peak: float                     # dB; 0 = the highest value in a file, between samples it may be more


def loudness(path: str | Path, track: str = "0:a:0", filters: str = "") -> Loudness:
    """Measure a track; with `filters`, the way it would sound after them."""
    chain = f"{filters},ebur128=peak=true:framelog=quiet".lstrip(",")
    text = messages_of_ffmpeg(["-i", path, "-map", track, "-af", chain, "-f", "null", "-"], duration(path),
                              f"measuring {track}")
    summary = text[text.rindex("Summary:"):]
    average, spread, peak = (float(re.search(rf"\b{name}:\s+(\S+)", summary)[1])
                             for name in ("I", "LRA", "Peak"))
    return Loudness(average, spread, max(peak, NOTHING))


# ---------------------------------------------------------------- level from moment to moment

def levels(path: str, track: str, start: float, end: float, step: float, averaged: int = 1) -> np.ndarray:
    """Level of the sound in dB (0 = the highest possible) for every `step` seconds.

    `averaged` = over how many steps to average, because the level of noise fluctuates. Where a track ends
    before the film, there is silence."""
    per_step = round(step * RATE)
    power = []
    for part_start in np.arange(start, end, PART):
        part_end = min(part_start + PART, end)
        expected = round((part_end - part_start) * RATE) // per_step * per_step
        samples = audio(path, track, part_start, part_end, rate=RATE)[:expected]
        samples = np.pad(samples, (0, expected - len(samples)))
        power.append((samples.reshape(-1, per_step) ** 2).mean(1))
    smooth = np.convolve(np.concatenate(power), np.ones(averaged) / averaged, "same")
    return 10 * np.log10(smooth + 1e-12)


def silence_limit(level: np.ndarray) -> float:
    """What counts as silence in this very sound: a studio is quieter than a street."""
    quiet, loud = np.percentile(level, [QUIETEST_PART, 95])
    return float(max(QUIETEST_FLOOR, min(quiet + ABOVE_THE_FLOOR, loud - BELOW_THE_LOUD)))
