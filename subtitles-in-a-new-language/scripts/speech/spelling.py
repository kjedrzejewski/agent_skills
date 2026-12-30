"""spelling.py -- places of a transcript that deserve a second listening because of their spelling.

  names_in(prompt)                          the names a prompt contains
  misspelled(segments, names, lang, …)      groups of segments, each short enough to be heard at once
  says_the_same(old, new, sounds)           whether a new text may take the place of the old one

Whisper sees the prompt only before the first half-minute of what it listens to. Shown before every half-minute,
it makes Whisper miss sentences, above all in loud scenes. So the text is first heard without it. Then the
places where the script is wrong, or where something sounds almost like one of the given names, are heard once
more, in short pieces with the prompt right before them. The new text is used only if nothing got lost.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from common.languages import SCRIPTS_WITHOUT_SPACES, Language, script_of, words
from common.sounds import Sounds, in_other_script, letters
from common.speech import Segment

AT_ONCE = 25.0              # s; Whisper hears half a minute at a time, and the prompt helps only there
LONGEST_NAME = (5, 8)       # words, or characters in scripts without spaces; a longer part of a prompt is a sentence
FEWEST_LETTERS = 4          # shorter names are almost like too many other words
ALMOST = 0.75               # two spellings of one name have so many letters of their sound in common...
LONG_NAME, ALMOST_LONG = 8, 0.7     # ...or a little fewer in a long one; not in Chinese: its syllables are alike
SAME_TEXT = 0.75            # so much of the text of a piece has to stay the same...
KEPT = 0.5                  # ...and so much of every single sentence in it, unless something else is said there


def _pieces(text: str) -> list[str]:
    """Words, and single characters in scripts without spaces."""
    return [piece for word in words(text)
            for piece in (word if script_of(word[0]) in SCRIPTS_WITHOUT_SPACES else [word])]


def names_in(prompt: str) -> list[str]:
    """"Lucía, Martín, Farmacia Salgado" -> the three names; sentences are left out."""
    def is_short(part: str) -> bool:
        return len(_pieces(part)) <= LONGEST_NAME[script_of(part[0]) in SCRIPTS_WITHOUT_SPACES]

    parts = (part.strip() for part in re.split(r"[,;:.!?…\n，、；：。！？]", prompt))
    return [part for part in parts if part and is_short(part)]


def _is_almost(name: str, text: str, sounds: Sounds | None) -> bool:
    """Whether the text contains something that sounds like the name but is spelled in another way."""
    if name.casefold() in text.casefold():
        return False
    wanted, parts = letters(name, sounds), [letters(piece, sounds) for piece in _pieces(text)]
    needed = ALMOST_LONG if len(wanted) >= LONG_NAME and not sounds else ALMOST
    if len(wanted) < FEWEST_LETTERS:
        needed = 1.0
    for start in range(len(parts)):
        found = ""                                          # as many words as it takes: "Mac Gregor" may be one
        for part in parts[start:]:
            found += part
            if SequenceMatcher(None, found, wanted, False).ratio() >= needed:
                return True
            if len(found) > len(wanted):
                break
    return False


def misspelled(segments: list[Segment], names: list[str], lang: Language | None,
               sounds: Sounds | None) -> list[list[Segment]]:
    """Neighbouring segments in groups of up to half a minute, but only groups with a doubtful spelling."""
    groups: list[list[Segment]] = []
    for segment in sorted(segments, key=lambda segment: segment.start):
        if groups and segment.end - groups[-1][0].start <= AT_ONCE:
            groups[-1].append(segment)
        else:
            groups.append([segment])

    def is_doubtful(segment: Segment) -> bool:
        return (bool(lang) and in_other_script(segment.text, lang)
                or any(_is_almost(name, segment.text, sounds) for name in names))
    return [group for group in groups if any(map(is_doubtful, group))]


def _kept(sentences: list[Segment], others: list[Segment], sounds: Sounds | None) -> bool:
    """Whether every sentence is found in the other text, or at least something else is said at its time."""
    whole = "".join(letters(other.text, sounds) for other in others)
    spoken = [(word.start, word.end) for other in others for word in other.words]
    for sentence in sentences:
        own = letters(sentence.text, sounds)
        blocks = SequenceMatcher(None, own, whole, False).get_matching_blocks()
        if sum(block.size for block in blocks) < KEPT * len(own):
            middle = (sentence.start + sentence.end) / 2
            if not any(start - 0.2 <= middle <= end + 0.2 for start, end in spoken):
                return False
    return True


def says_the_same(old: list[Segment], new: list[Segment], sounds: Sounds | None) -> bool:
    """A few words may be spelled differently, but no sentence may be missing or added."""
    texts = ["".join(letters(segment.text, sounds) for segment in segments) for segments in (old, new)]
    return (SequenceMatcher(None, *texts, False).ratio() >= SAME_TEXT
            and _kept(old, new, sounds) and _kept(new, old, sounds))
