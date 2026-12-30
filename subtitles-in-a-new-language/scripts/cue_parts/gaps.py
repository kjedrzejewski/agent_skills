"""gaps.py -- what the cues lack compared with a transcript or with other subtitles.

The words of both texts are lined up in order of time. Words that only the transcript has are speech without
a cue; this also finds a missing line inside a long segment that otherwise agrees. Chinese characters are
compared by their sound, if that is known (shared/sounds.py). Subtitles in another language share no words with
the cues, so for them only the times are compared.
"""
from __future__ import annotations

import difflib
import statistics
from dataclasses import dataclass, field

from common.languages import SCRIPTS_WITHOUT_SPACES, script_of, syllables, words
from common.sounds import Sounds

from .sources import Speech, said_during, word_places

PAUSE = 1.5             # s; the texts are lined up separately between pauses of this length
FAR_APART = 4.0         # s; equal words further apart than this are not the same moment of the film
NEAR = 0.7              # s; how far from a cue its speech may be, because transcripts are not exact
AGREES = 0.6            # a cue agrees with the speech when this part of its words is heard
SAME_LANGUAGE = 0.15    # with a smaller part of common words the two files are in different languages
COVERED = 0.35          # with times only: a subtitle has a cue when cues cover this part of its time
FEWEST_WORDS = 2        # shorter additions (a "well", a repeated word) are normal in transcripts…
FEWEST_CHARACTERS = 3   # …and so are these where characters are compared instead of words
BY_CHARACTER = (*SCRIPTS_WITHOUT_SPACES, "Hang")        # Korean has spaces, but writers put them differently
FEWEST_FOR_DELAY = 5    # cues that agree exactly; from fewer the delay would be chance
OPENING = "¿¡«„“‘\"'(（「『"
CLOSING = ".,;:!?…»”’\"')、。，！？；：」』）"


@dataclass
class Token:
    """One word (or character, see BY_CHARACTER) with its place in the text and its approximate time."""
    word: str
    sound: str              # what is compared: the word itself, or how the character is pronounced
    time: float
    owner: int              # index of the cue or of the segment it comes from
    first: int
    last: int
    matched: bool = False


@dataclass
class Comparison:
    """`missing`: speech without a cue; `silent`: cues nobody says; `different`: (cue, what is heard)."""
    same_language: bool
    missing: list[Speech] = field(default_factory=list)
    silent: list[dict] = field(default_factory=list)
    different: list[tuple[dict, str]] = field(default_factory=list)
    delay: float | None = None      # s; how much later than the speech the cues start (median)


# ---------------------------------------------------------------- lining up the words

def _tokens(owner: int, item: Speech, sounds: Sounds | None) -> list[Token]:
    """Words of one text. Without word times they are spread evenly over the time of the text."""
    places, pronounced = word_places(item), sounds(item.text) if sounds else {}
    lowered, tokens, at = item.text.lower(), [], 0
    pieces = [piece for word in words(item.text)
              for piece in (word if script_of(word[0]) in BY_CHARACTER else [word])]
    for word in pieces:
        first = lowered.find(word, at)
        if first < 0:                                   # a letter whose small form is longer than the capital
            continue
        at = first + len(word)
        time = item.start + (item.end - item.start) * (first + at) / 2 / len(item.text)
        time = next((middle for begin, end, middle in places if begin <= first < end), time)
        tokens.append(Token(word, pronounced.get(first, word), time, owner, first, at))
    return tokens


def _stretches(spoken: list[Speech], shown: list[Speech]) -> list[tuple[list[int], list[int]]]:
    """Parts of the film between pauses, as places in the two lists. Equal words are looked for within one
    part, so that a sentence said again ten minutes later does not match."""
    everything = sorted([(item.start, item.end, 0, i) for i, item in enumerate(spoken)]
                        + [(item.start, item.end, 1, i) for i, item in enumerate(shown)])
    parts: list[tuple[list[int], list[int]]] = []
    reached = float("-inf")
    for start, end, side, place in everything:
        if start - reached > PAUSE:
            parts.append(([], []))
        parts[-1][side].append(place)
        reached = max(reached, end)
    return parts


def _line_up(spoken: list[Token], shown: list[Token]) -> list[tuple[list[Token], int]]:
    """Mark the common words. Returns runs of words that are only spoken, each with the number of words
    that the cues show in their place."""
    matcher = difflib.SequenceMatcher(None, [t.sound for t in spoken], [t.sound for t in shown], autojunk=False)
    runs = []
    for tag, a0, a1, b0, b1 in matcher.get_opcodes():
        if tag == "equal":
            for heard, seen in zip(spoken[a0:a1], shown[b0:b1]):
                heard.matched = seen.matched = abs(heard.time - seen.time) <= FAR_APART
        elif a1 > a0:
            runs.append((spoken[a0:a1], b1 - b0))
    return runs


# ---------------------------------------------------------------- speech without a cue

def _with_punctuation(text: str, first: int, last: int) -> str:
    """The part of a text between two places, with the punctuation that belongs to it."""
    while first > 0 and text[first - 1] in OPENING:
        first -= 1
    while last < len(text) and text[last] in CLOSING:
        last += 1
    return text[first:last].strip()


def _has_a_cue_near(item: Speech, cues: list[dict]) -> bool:
    return any(cue["start"] - NEAR < item.end and cue["end"] + NEAR > item.start for cue in cues)


def _is_read_aloud(run: list[Token], cues: list[dict], sounds: Sounds | None) -> bool:
    """Whether somebody reads a sign or a letter that has a cue of its own."""
    start, end = run[0].time - NEAR, run[-1].time + NEAR
    visible = {token.sound for cue in cues if cue["kind"] not in ("dialogue", "song") and cue["start"] < end
               and cue["end"] > start for token in _tokens(0, Speech(start, end, cue["text"]), sounds)}
    return sum(token.sound in visible for token in run) >= AGREES * len(run)


def _missing(runs: list[tuple[list[Token], int]], speech: list[Speech], cues: list[dict],
             sounds: Sounds | None) -> list[Speech]:
    """Runs with clearly more words than the cues show in their place; the longest first."""
    found = []
    for run, shown_instead in runs:
        for owner in dict.fromkeys(token.owner for token in run):
            item, part = speech[owner], [token for token in run if token.owner == owner]
            by_character = script_of(part[0].word[0]) in BY_CHARACTER
            enough = len(part) - shown_instead >= (FEWEST_CHARACTERS if by_character else FEWEST_WORDS)
            if _is_read_aloud(part, cues, sounds) or not enough and _has_a_cue_near(item, cues):
                continue
            is_whole = len(part) == len(_tokens(owner, item, None))
            start, end = (item.start, item.end) if is_whole else (part[0].time - 0.2, part[-1].time + 0.2)
            text = _with_punctuation(item.text, part[0].first, part[-1].last)
            found.append(Speech(max(0.0, start), end, text, doubt=item.doubt))
    return sorted(found, key=lambda item: -syllables(item.text))


# ---------------------------------------------------------------- comparison

def _delay(cues: list[dict], speech: list[Speech]) -> float | None:
    """How much later than the speech the cues start, from cues that have the same words as one segment."""
    differences = []
    for cue in cues:
        near = [item for item in speech if abs(item.start - cue["start"]) < FAR_APART]
        same = [item for item in near if words(item.text) == words(cue["text"])]
        if len(same) == 1:
            differences.append(cue["start"] - same[0].start)
    return statistics.median(differences) if len(differences) >= FEWEST_FOR_DELAY else None


def _covered(start: float, end: float, others: list[tuple[float, float]]) -> float:
    """Which part of a time is covered by other times."""
    near = [(a, b) for a, b in others if a < end and b > start]
    steps = [start + (end - start) * (i + 0.5) / 20 for i in range(20)]
    return sum(any(a <= step <= b for a, b in near) for step in steps) / len(steps)


def _is_heard(shown: list[Token], heard: list[Token]) -> bool:
    """Whether the words of a cue are said while it is on the screen. This settles places where the long texts
    were lined up differently, because a phrase occurs twice."""
    matcher = difflib.SequenceMatcher(None, [t.sound for t in heard], [t.sound for t in shown], autojunk=False)
    return sum(block.size for block in matcher.get_matching_blocks()) >= AGREES * len(shown)


def _compare_times(cues: list[dict], speech: list[Speech]) -> Comparison:
    """For subtitles in another language: only whether something is there at the same time."""
    times = [(cue["start"], cue["end"]) for cue in cues]
    said = [item for item in speech if item.kind == "dialogue"]
    missing = [item for item in said if _covered(item.start, item.end, times) < COVERED]
    said_times = [(item.start, item.end) for item in said]
    silent = [cue for cue in cues if cue["kind"] == "dialogue"
              and _covered(cue["start"], cue["end"], said_times) < COVERED]
    return Comparison(False, sorted(missing, key=lambda item: -syllables(item.text)),
                      sorted(silent, key=lambda cue: -syllables(cue["text"])))


def compare(cues: list[dict], speech: list[Speech], sounds: Sounds | None = None) -> Comparison:
    """Compare the cues with what another file says; every list starts with the most important item. `sounds`
    tells how the characters are pronounced, so that only places that sound different are listed."""
    voiced = [cue for cue in cues if cue["kind"] in ("dialogue", "song")]
    said = [item for item in speech if item.kind != "sign"]
    shown = [Speech(cue["start"], cue["end"], cue["text"]) for cue in voiced]
    said_tokens = [_tokens(i, item, sounds) for i, item in enumerate(said)]
    shown_tokens = [_tokens(i, item, sounds) for i, item in enumerate(shown)]
    runs = []
    for said_here, shown_here in _stretches(said, shown):
        runs += _line_up([token for i in said_here for token in said_tokens[i]],
                         [token for i in shown_here for token in shown_tokens[i]])
    common_words = sum(token.matched for tokens in said_tokens for token in tokens)
    if common_words < SAME_LANGUAGE * min(sum(map(len, said_tokens)), sum(map(len, shown_tokens))):
        return _compare_times(cues, speech)

    result = Comparison(True, _missing(runs, said, cues, sounds), delay=_delay(voiced, said))
    differences = []
    for cue, tokens in zip(voiced, shown_tokens):
        if cue["kind"] == "song" or not tokens:         # recognition of singing is a guess
            continue
        unheard = sum(not token.matched for token in tokens) / len(tokens)
        if unheard <= 1 - AGREES:
            continue
        if any(item.start - NEAR < cue["end"] and item.end + NEAR > cue["start"] for item in said):
            heard = said_during(cue, said)
            if not _is_heard(tokens, _tokens(0, Speech(cue["start"], cue["end"], heard), sounds)):
                differences.append((unheard * syllables(cue["text"]), cue, heard))
        else:
            result.silent.append(cue)
    result.silent.sort(key=lambda cue: -syllables(cue["text"]))
    differences.sort(key=lambda item: -item[0])
    result.different = [(cue, heard) for _, cue, heard in differences]
    return result
