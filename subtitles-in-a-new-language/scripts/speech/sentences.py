"""sentences.py -- turns the segments of a speech recogniser into subtitles: sensible length, exact times.

  tidy(segments, level, lang)       split what is too long, then move starts and ends to where the voice is

Whisper gives the times of words a few tenths of a second early and counts silence before a word as a part of
it. The loudness of the recording knows better: speech begins where the sound rises and ends where it falls.
"""
from __future__ import annotations

from unicodedata import category

import numpy as np

from common.languages import Language, syllables, text_length
from common.speech import Segment, Word

from .sound import STEP, rises

LONGEST = 7.0               # seconds a subtitle may stay on screen
LINE = 42                   # characters in a line of a language that is not in the language table
LONG_PAUSE = 1.0            # seconds of silence that always separate two subtitles
SENTENCE_END, PHRASE_END = ".!?…。！？", ",;:、，；：—"
USUAL_DELAY, MOST_DELAY = 0.25, 1.0     # how much later than Whisper says the voice begins or ends, seconds
NEIGHBOURS = 15             # seconds within which this delay is much the same
REACH = 0.4                 # a single voice may differ from the common delay by so many seconds
CLEAR_CHANGE = 0.1          # weaker changes of the sound (0…1) prove nothing
SYLLABLE = 0.25             # seconds a syllable usually takes, and the most it takes in slow speech
SLOW_SYLLABLE = 0.45


# ---------------------------------------------------------------- length

def _pause(words: list[Word], i: int) -> float:
    return words[i].start - words[i - 1].end


def _cut_quality(words: list[Word], i: int, lang: Language | None) -> float:
    """How good it is to cut before word i: in a pause, after a sentence, and not far from the middle."""
    before = sum(len(word.text) for word in words[:i])
    middle = abs(before / sum(len(word.text) for word in words) - 0.5)
    last = words[i - 1].text.strip()
    punctuation = 3 if last[-1:] in SENTENCE_END else 1.5 if last[-1:] in PHRASE_END else 0
    dangling = 2 if lang and last.lower() in lang.no_line_end else 0    # "the" needs what follows
    return 4 * min(_pause(words, i), 2 * LONG_PAUSE) + punctuation - dangling - 2 * middle


def _part(words: list[Word]) -> Segment:
    text = "".join(word.text for word in words).strip()
    confidence = float(np.mean([word.confidence for word in words]))
    return Segment(words[0].start, words[-1].end, text, confidence, words)


def _places(words: list[Word]) -> list[int]:
    """Where a segment may be cut: before a space or after punctuation. In scripts without spaces every
    character is a "word"; without punctuation any place has to do, but not before a combining mark."""
    good = [i for i in range(1, len(words))
            if words[i].text[:1] == " " or words[i - 1].text.strip()[-1:] in SENTENCE_END + PHRASE_END]
    return good or [i for i in range(1, len(words)) if category(words[i].text[:1] or " ")[0] != "M"]


def _is_pause(words: list[Word], i: int) -> bool:
    """A silence between two utterances. Next to a single word it is mostly a mistake in the word times."""
    ends_phrase = words[i - 1].text.strip()[-1:] in SENTENCE_END + PHRASE_END
    return _pause(words, i) >= LONG_PAUSE and (ends_phrase or 2 <= i <= len(words) - 2)


def split_long(segment: Segment, lang: Language | None) -> list[Segment]:
    """The segment itself, or its parts when it is too long for a subtitle of two lines."""
    words, places = segment.words, _places(segment.words)
    line = lang.line if lang else LINE
    lines = text_length(segment.text, lang) / line
    lasts_long = segment.end - segment.start > LONGEST and lines > 1    # a short text only contains silence
    if not places or not (lines > 2 or lasts_long or any(_is_pause(words, i) for i in places)):
        return [segment]
    cut = max(places, key=lambda i: _cut_quality(words, i, lang))
    return [part for half in (words[:cut], words[cut:]) for part in split_long(_part(half), lang)]


# ---------------------------------------------------------------- times

def _clearest(changes: np.ndarray, first: float, last: float, expected: float) -> float:
    """Time of the clearest change between two times, preferably near the expected one, which is the answer
    when nothing changes clearly."""
    begin, end = max(0, round(first / STEP)), min(len(changes), round(last / STEP) + 1)
    if end <= begin or changes[begin:end].max() < CLEAR_CHANGE:
        return expected
    times = np.arange(begin, end) * STEP
    nearness = np.exp(-((times - expected) / REACH) ** 2)
    return float(times[(changes[begin:end] * nearness).argmax()])


def _follow(times: np.ndarray, changes: np.ndarray) -> list[float]:
    """Each time moved to a change of the sound: rises for starts, falls for ends.

    First the common delay: the one under which most of the neighbours meet a change. Then every time goes to
    the clearest change around its own place."""
    delays = np.arange(0, MOST_DELAY, STEP)
    unusual = 0.3 * np.abs(delays - USUAL_DELAY)            # decides where the sound says little
    moved = []
    for time in times:
        neighbours = times[np.abs(times - time) <= NEIGHBOURS]
        neighbours = neighbours[np.abs(neighbours - time).argsort()][:9]
        places = np.round((neighbours[:, None] + delays) / STEP).astype(int).clip(0, len(changes) - 1)
        expected = time + delays[(changes[places].mean(axis=0) - unusual).argmax()]
        moved.append(_clearest(changes, expected - REACH, expected + REACH, expected))
    return moved


def _set_times(segment: Segment, old_start: float, start: float, end: float) -> None:
    """New limits for a segment. Its words are early by as much as the segment was, so they move along."""
    stretch = (end - start) / max(segment.end - old_start, 0.01)
    for word in segment.words:
        word.start = start + max(0.0, word.start - old_start) * stretch
        word.end = start + max(0.0, word.end - old_start) * stretch
    segment.start, segment.end = start, end


def move_to_voice(segments: list[Segment], level: np.ndarray, lang: Language | None) -> None:
    """Starts go to where the sound rises, ends to where it falls."""
    up, down = rises(level), rises(level[::-1])[::-1]
    starts = _follow(np.array([segment.start for segment in segments]), up)
    ends = _follow(np.array([segment.end for segment in segments]), down)
    for segment, start, end in zip(segments, starts, ends):
        old_start, count = segment.start, syllables(segment.text, lang)
        if segment.end - segment.start > SLOW_SYLLABLE * count + 1.2:   # silence was counted in, and the
            old_start = segment.end - SYLLABLE * count                  # words are at the end of it
            start = _clearest(up, segment.start, segment.end - 0.1, old_start)
        end = min(max(start + 0.1, end), len(level) * STEP)
        _set_times(segment, old_start, start, end)
    for segment, following in zip(segments, segments[1:]):
        if segment.start < following.start < segment.end:
            segment.end = following.start
            for word in segment.words:
                word.start, word.end = min(word.start, segment.end), min(word.end, segment.end)


def tidy(segments: list[Segment], level: np.ndarray, lang: Language | None) -> list[Segment]:
    """Segments of a sensible length whose times follow the voice."""
    parts = [part for segment in segments for part in split_long(segment, lang)]
    move_to_voice(parts, level, lang)
    return parts
