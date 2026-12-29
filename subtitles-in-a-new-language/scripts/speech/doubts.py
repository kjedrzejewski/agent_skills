"""doubts.py -- finds text that was probably never said, and says why.

  find_doubts(segments, level, loud)      fills the field `suspicious` of every doubtful segment

Whisper always answers, also when it hears only music, noise or nothing. Then it repeats itself or writes
what it met most often in its training: signatures of subtitle makers and thanks to viewers. The list of
such sentences is in hallucinations.json.
"""
from __future__ import annotations

import json
import re
import statistics
from pathlib import Path

import numpy as np

from common.languages import words
from common.speech import Segment

from .sound import STEP

SENTENCES = json.loads((Path(__file__).parent.parent / "hallucinations.json").read_text(encoding="utf-8"))
SILENCE = 40                # dB below the loud parts of the recording; even whispered lines stay within 30
LOOP, LONG_LOOP = 3, 8      # the same text so many times in a row: a loop if evenly spaced, or in any case
EVEN = 0.35                 # spacing is even when it varies less than this part of its average
UNCLEAR = 0.3               # confidence; below it hardly a word is right
SOUND = r"\[[^\]]*\]|\([^)]*\)|（[^）]*）|【[^】]*】|\*[^*]*\*|[♪♫]"         # [music], (applause), ♪


def _key(text: str) -> str:
    """Only the words, so that spelling and punctuation make no difference: " thanks for watching "."""
    return f" {' '.join(words(re.sub('[’\']', ' ', text)))} "


def _keys(group: str) -> list[str]:
    """All sentences of a group, longest first, because a short one may be a part of a long one."""
    return sorted((_key(s) for texts in SENTENCES[group].values() for s in texts), key=len, reverse=True)


ANYWHERE, BEGINNING, WHOLE = _keys("anywhere"), _keys("beginning"), _keys("whole")


# ---------------------------------------------------------------- one segment

def is_invented(text: str) -> bool:
    """Whether this is one of the sentences that Whisper writes when nobody speaks."""
    key = _key(text)
    if any(part in key for part in ANYWHERE) or any(key.startswith(part) for part in BEGINNING):
        return True
    rest = key
    for sentence in WHOLE:
        rest = rest.replace(sentence, " ")
    return rest != key and len(rest.strip()) <= 0.2 * len(key)


def is_sound(text: str) -> bool:
    """A description of a sound in brackets, such as "[music]", is not speech."""
    return re.search(SOUND, text) is not None and not words(re.sub(SOUND, "", text))


def repeats_itself(text: str) -> int:
    """How many times a text consists of the same words: "no no no no" -> 4; an ordinary sentence -> 1."""
    found = words(text)
    for length in range(1, len(found) // 2 + 1):
        if all(found[i] == found[i - length] for i in range(length, len(found))):
            return len(found) // length
    return 1


def is_silent(segment: Segment, level: np.ndarray, loud: float) -> bool:
    """Whether even the loudest third of a second is far quieter than the loud parts of the recording."""
    stretch = level[int(segment.start / STEP):int(segment.end / STEP) + 1]
    count = min(len(stretch), round(0.3 / STEP))
    if count == 0:                                          # after the end of the sound
        return True
    return np.convolve(stretch, np.ones(count) / count, "valid").max() < loud - SILENCE


# ---------------------------------------------------------------- all segments

def _mark_loops(segments: list[Segment]) -> None:
    """The same text again and again. The first one stays: it is often real, and the rest is its echo."""
    first = 0
    keys = [_key(segment.text) for segment in segments]
    while first < len(segments):
        end = first + 1
        while end < len(segments) and keys[end] == keys[first]:
            end += 1
        count = end - first
        if count >= LOOP:
            steps = [b.start - a.start for a, b in zip(segments[first:end], segments[first + 1:end])]
            uneven = statistics.pstdev(steps) / max(statistics.mean(steps), 1e-9)
            if count >= LONG_LOOP or uneven < EVEN:         # people do not repeat themselves so evenly
                for segment in segments[first + 1:end]:
                    segment.suspicious = segment.suspicious or f"repeated {count} times in a row"
        first = end


def find_doubts(segments: list[Segment], level: np.ndarray, loud: float) -> None:
    """Say in `suspicious` why a segment was probably never spoken. `level` starts at the same moment as the
    times of the segments; `loud` is the level of the loud parts of the whole recording."""
    for segment in segments:
        if segment.suspicious:                              # Whisper itself was only guessing
            continue
        if is_invented(segment.text):
            segment.suspicious = "typical invented sentence"
        elif is_sound(segment.text):
            segment.suspicious = "description of a sound"
        elif is_silent(segment, level, loud):
            segment.suspicious = "text in silence"
        elif repeats_itself(segment.text) >= LONG_LOOP:
            segment.suspicious = f"repeats itself {repeats_itself(segment.text)} times"
        elif segment.confidence < UNCLEAR:
            segment.suspicious = f"hardly understood, confidence {segment.confidence:.2f}"
    _mark_loops(segments)
