"""sound.py -- what can be read from a recording itself: loudness, silences, times of words.

  samples(file)                     the recording as an array, 44100 samples per second
  levels, silence_level, silences   loudness of every 10 ms and the quiet stretches in it
  words_of_sentence                 word times of one sentence, from its pauses and the length of its words
  words_of_scene                    the same for a longer recording, with the help of speech recognition
"""
from __future__ import annotations

import math
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

from common.media import audio

RATE = 44100                # samples per second of the voice; most speech services use it
FRAME = RATE // 100         # loudness is measured in steps of 10 ms
SILENCE_DB = -42.0          # quieter than the loudest moment of the recording by this much is silence
BREATH = 1.6                # inside a sentence breathing counts as silence too: the limit is a bit higher

SHORTEST_PAUSE = 10         # frames of silence that may be a pause between words, not a consonant
NO_PUNCTUATION = 30         # frames; a pause where there is no punctuation has to fit better by this much
WORST_FIT = 60              # frames; a pause farther than this from the end of any word is left out


def samples(file: str | Path) -> np.ndarray:
    """A recording as mono samples from -1 to 1."""
    return audio(file, rate=RATE)


# ---------------------------------------------------------------- loudness and silence

def levels(sound: np.ndarray) -> np.ndarray:
    """Loudness (root mean square) of every 10 ms."""
    count = max(0, len(sound) - 1) // FRAME
    return np.sqrt((sound[:count * FRAME].reshape(count, FRAME) ** 2).mean(axis=1))


def silence_level(level: np.ndarray) -> float:
    """Below this loudness nobody speaks."""
    return float(level.max(initial=0.0)) * 10 ** (SILENCE_DB / 20)


def silences(level: np.ndarray, limit: float, shortest: int) -> list[tuple[int, int]]:
    """Stretches quieter than the limit: (first frame, frame after the last)."""
    quiet = np.concatenate([[False], level < limit, [False]]).astype(int)
    changes = np.flatnonzero(np.diff(quiet))
    return [(int(a), int(b)) for a, b in zip(changes[::2], changes[1::2]) if b - a >= shortest]


# ---------------------------------------------------------------- times of words in one sentence

def words_of_sentence(sound: np.ndarray, words: list[str]) -> list[list] | None:
    """Times of the words of one sentence: [word, start, end]; None for a recording without sound.

    A pause in the sound belongs to the end of some word, most likely one with punctuation. These places are
    found first; between them the words share the time by their length. Usually right to about 0.1 s."""
    level = levels(sound)
    limit = BREATH * silence_level(level)
    loud = np.flatnonzero(level > limit)
    if not len(loud):
        return None
    first, last = int(loud[0]), int(loud[-1]) + 1
    pauses = [(a, b) for a, b in silences(level, limit, SHORTEST_PAUSE) if first < a and b < last]

    weights = np.array([_weight(word) for word in words])
    speech = (last - first) - sum(b - a for a, b in pauses)
    expected = np.cumsum(weights) / weights.sum() * speech      # frames of speech until the end of each word
    timed, begin, used, silent = [], first, 0, 0
    for a, b in pauses:
        heard = a - first - silent                              # frames of speech until this pause
        silent += b - a
        fits = [(abs(expected[k] - heard) + (NO_PUNCTUATION if words[k][-1].isalnum() else 0), k)
                for k in range(used, len(words) - 1)]
        if fits and min(fits)[0] < WORST_FIT:
            word = min(fits)[1]
            timed += _share_time(words[used:word + 1], begin / 100, a / 100)
            begin, used = b, word + 1
    return timed + _share_time(words[used:], begin / 100, last / 100)


def _weight(word: str) -> int:
    """How long a word takes, compared with others: its letters, and a little for its beginning."""
    return 1 + sum(character.isalnum() for character in word)


def _share_time(words: list[str], start: float, end: float) -> list[list]:
    """Divide a stretch of time among words by their length."""
    weights = [_weight(word) for word in words]
    limits = start + (end - start) * np.concatenate([[0], np.cumsum(weights)]) / sum(weights)
    return [[word, round(float(a), 3), round(float(b), 3)] for word, a, b in zip(words, limits, limits[1:])]


# ---------------------------------------------------------------- times of words in a whole scene

def words_of_scene(sound: np.ndarray, sentences: list[list[str]], heard: list[tuple]) -> list[list] | None:
    """Times of all words of a recording with several sentences; `heard` is what speech recognition returned.

    Recognition shows only roughly where the sentences are, because its times can be half a second wrong. So
    every border between sentences moves to a real silence: a long one, near the expected place. The times of
    the words between two borders then come from the sound, which is more exact."""
    expected = _expected_borders(sentences, heard)
    if expected is None:
        return None
    level = levels(sound)
    quiet = [(a / 100, b / 100) for a, b in silences(level, BREATH * silence_level(level), SHORTEST_PAUSE)]
    borders = _nearest_silences(expected, quiet) or [(moment, moment) for moment in expected]
    starts, ends = [0.0, *(b for _, b in borders)], [*(a for a, _ in borders), len(sound) / RATE]
    timed = []
    for words, start, end in zip(sentences, starts, ends):
        own = words_of_sentence(sound[int(start * RATE):int(end * RATE)], words)
        if own is None:
            return None                                         # a sentence without sound
        timed += [[word, round(start + a, 3), round(start + b, 3)] for word, a, b in own]
    return timed


def _expected_borders(sentences: list[list[str]], heard: list[tuple]) -> list[float] | None:
    """Roughly when each sentence but the last one ends, from letters that were heard as they are written."""
    def letters(text: str) -> str:
        return "".join(character for character in text.lower() if character.isalnum())

    written = [letters("".join(words)) for words in sentences]
    found, times = "", []
    for text, start, end in heard:
        own = letters(text)
        found += own
        times += [start + (end - start) * (number + 0.5) / len(own) for number in range(len(own))]
    blocks = SequenceMatcher(None, "".join(written), found, autojunk=False).get_matching_blocks()
    same = [(a + i, times[b + i]) for a, b, size in blocks for i in range(size)]
    if not same:
        return None
    ends = np.cumsum([len(text) for text in written])[:-1]
    return np.interp(ends - 0.5, [place for place, _ in same], [moment for _, moment in same]).tolist()


def _nearest_silences(expected: list[float], quiet: list[tuple]) -> list[tuple[float, float]] | None:
    """A silence for every border, in the same order. The best choice has much silence and little distance
    from the expected places, both in seconds. A sentence is expected to end where its silence begins, because
    recognition counts a silence to the word after it. None if there are fewer silences than borders."""
    if len(quiet) < len(expected):
        return None
    best = [(0.0, [])] + [(-math.inf, [])] * len(expected)      # value and silences for the first N borders
    for start, end in quiet:
        for number in range(len(expected), 0, -1):              # backwards: one silence serves one border
            value = best[number - 1][0] + (end - start) - abs(start - expected[number - 1])
            if value > best[number][0]:
                best[number] = (value, [*best[number - 1][1], (start, end)])
    return best[-1][1]
