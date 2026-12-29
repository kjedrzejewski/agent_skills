"""sources.py -- other files that say what is spoken: subtitles in any language and transcripts.

  read_speech(file)           -> list of Speech, from SRT, VTT, ASS or the JSON file of a transcription
  kinds_of(subtitles)         dialogue, song or sign, as far as the subtitle file shows it
  said_during(cue, speech)    -> what the file says while a cue is on the screen
"""
from __future__ import annotations

import bisect
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from common.subtitles import Subtitle, plain_text, read_subtitles, read_text
from common.system import fail

# How ASS files usually name the styles of songs and of translated signs; everything else is dialogue
SONG_STYLE = re.compile(r"song|lyric|karaoke|insert|^(op|ed)(\W|\d|_|$)|opening|ending", re.I)
SIGN_STYLE = re.compile(r"(?<!de)sign|(?<!sub)title|caption|screen|typeset|credit|note", re.I)
NOTES = "♪♫♬"
TRANSLATORS_NOTE = re.compile(r"\W*(t/?n|tl note|translator'?s? note)\s*[:：]", re.I)

SHARED_TIME = 0.35          # a subtitle belongs to a cue when they share this part of the shorter one's time
MOSTLY = 0.7                # a segment that lies in the cue for this part of its time is taken whole
WORD_MARGIN = 0.25          # s; how far the time of a transcribed word may be off
LONGEST = 60.0              # s; no subtitle and no segment of a transcript lasts longer


@dataclass
class Speech:
    """One subtitle or one segment of a transcript."""
    start: float
    end: float
    text: str
    kind: str = "dialogue"
    doubt: str = ""                                                  # why the transcript may be wrong here
    words: list[tuple[float, float, str]] = field(default_factory=list)     # (start, end, word), when known


# ---------------------------------------------------------------- reading

def kinds_of(subtitles: list[Subtitle]) -> list[str]:
    """Kind of every subtitle: "song" or "sign" when its style, a note sign or a place of its own shows it.

    In some files every line has a place (\\pos), or the dialogue has a style like "Caption". There it means
    nothing."""
    placed = [bool(re.search(r"\\(pos|move)\(", s.text)) for s in subtitles]
    placing_means_sign = sum(placed) < len(subtitles) / 2
    kinds = []
    for subtitle, has_place in zip(subtitles, placed):
        if SONG_STYLE.search(subtitle.style) or any(note in subtitle.text for note in NOTES):
            kinds.append("song")
        elif SIGN_STYLE.search(subtitle.style) or (has_place and placing_means_sign):
            kinds.append("sign")
        else:
            kinds.append("dialogue")
    if "dialogue" not in kinds:
        return ["dialogue" if kind == "sign" else kind for kind in kinds]
    return kinds


def _word(data: list | dict) -> tuple[float, float, str]:
    """[word, start, end], or {"word", "start", "end"} as most programs for transcription write it."""
    word, start, end = (data["word"], data["start"], data["end"]) if isinstance(data, dict) else data
    return float(start), float(end), word


def _segment(data: dict) -> Speech:
    return Speech(float(data["start"]), float(data["end"]), data["text"].strip(),
                  doubt=str(data.get("suspicious") or ""), words=list(map(_word, data.get("words") or [])))


def _read_transcript(path: Path) -> list[Speech]:
    """Segments of a transcription: {"segments": [{"start", "end", "text", "suspicious", "words"}, …]}."""
    try:
        data = json.loads(read_text(path))
        segments = data["segments"] if isinstance(data, dict) else data
        return [_segment(s) for s in segments if s["text"].strip()]
    except (ValueError, KeyError, TypeError):
        fail(f"{path.name} is not a transcript: expected \"segments\" with \"start\", \"end\" and \"text\"")


def read_speech(path: str | Path) -> list[Speech]:
    """Everything a file says, in order of time, without the notes of translators, which nobody says."""
    path = Path(path)
    if path.suffix.lower() == ".json":
        if not path.is_file():
            fail(f"No such file: {path}")
        return sorted(_read_transcript(path), key=lambda s: s.start)
    subtitles = read_subtitles(path)
    speech = [Speech(s.start, s.end, plain_text(s.text).strip(NOTES + " "), kind)
              for s, kind in zip(subtitles, kinds_of(subtitles))]
    return [item for item in speech if item.text and not TRANSLATORS_NOTE.match(item.text)]


# ---------------------------------------------------------------- what is said during a cue

def word_places(speech: Speech) -> list[tuple[int, int, float]]:
    """(first character, last character, middle of the time) of every word whose time is known."""
    places, at = [], 0
    for start, end, word in speech.words:
        first = speech.text.find(word.strip(), at)
        if word.strip() and first >= 0:
            at = first + len(word.strip())
            places.append((first, at, (start + end) / 2))
    return places


def _fits(cue: dict, speech: Speech) -> bool:
    """Whether both hold the same sort of text: a sign does not say what somebody says at that moment."""
    if cue["kind"] == "dialogue":
        return speech.kind == "dialogue"
    if cue["kind"] == "song":
        return speech.kind != "sign"
    return speech.kind == "sign"


def _shared_time(cue: dict, speech: Speech) -> float:
    return min(cue["end"], speech.end) - max(cue["start"], speech.start)


def _share_enough_time(cue: dict, speech: Speech) -> bool:
    shorter = min(cue["end"] - cue["start"], speech.end - speech.start)
    return _shared_time(cue, speech) > 0 and _shared_time(cue, speech) >= SHARED_TIME * shorter


def _part_during(cue: dict, speech: Speech) -> str:
    """The words of a segment that fall into the cue. The whole text when the segment mostly lies in the cue,
    because the times of single words are not exact, or when they are not known."""
    places = word_places(speech)
    if not places or _shared_time(cue, speech) >= MOSTLY * (speech.end - speech.start):
        return speech.text
    inside = [(first, last) for first, last, middle in places
              if cue["start"] - WORD_MARGIN <= middle <= cue["end"] + WORD_MARGIN]
    return speech.text[inside[0][0]:inside[-1][1]] if inside else ""


def said_during(cue: dict, speech: list[Speech]) -> str:
    """What the file says while the cue is on the screen; several subtitles are separated by " / ".
    `speech` has to be in order of time, as `read_speech` returns it."""
    first = bisect.bisect_left(speech, cue["start"] - LONGEST, key=lambda item: item.start)
    last = bisect.bisect_left(speech, cue["end"], key=lambda item: item.start)
    pieces = [" ".join(_part_during(cue, item).split()) for item in speech[first:last]
              if _fits(cue, item) and _share_enough_time(cue, item)]
    return " / ".join(dict.fromkeys(piece for piece in pieces if piece))
