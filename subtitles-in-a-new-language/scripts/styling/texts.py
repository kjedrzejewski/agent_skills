"""texts.py -- pairs every subtitle of the translation with its cue."""
from __future__ import annotations

import re
from dataclasses import dataclass

from common.media import clock, parse_time
from common.subtitles import BOTTOM, Subtitle, read_subtitles, read_text
from common.system import fail

from .layout import SPOKEN

SAME_START = 0.05               # seconds; a subtitle and its cue start together, apart from rounding


@dataclass
class Text:
    """One subtitle, and what cues.json knows about it."""
    number: int                 # its place in the file, from 1
    start: float
    end: float
    text: str
    position: int               # wanted place on the screen, numbered as on a numeric keypad
    cue: dict

    @property
    def kind(self) -> str:
        return self.cue["kind"]


def written_numbers(path: str) -> dict[tuple[float, float], list[int]]:
    """The numbers in an SRT file, by time. When two subtitles begin and end together, only the number tells
    which cue each of them belongs to."""
    header = r"^(\d+)[ \t]*\n[ \t]*([\d:]+[,.]\d+)[ \t]*-->[ \t]*([\d:]+[,.]\d+)"
    numbers: dict[tuple[float, float], list[int]] = {}
    for number, start, end in re.findall(header, read_text(path), re.M):
        times = round(parse_time(start), 3), round(parse_time(end), 3)
        numbers.setdefault(times, []).append(int(number))
    return numbers


def nearest_cue(subtitle: Subtitle, free: dict[int, dict]) -> dict | None:
    """The cue that shares most time with the subtitle."""
    def shared_time(cue: dict) -> float:
        return min(cue["end"], subtitle.end) - max(cue["start"], subtitle.start)

    nearest = max(free.values(), key=shared_time, default=None)
    return nearest if nearest and shared_time(nearest) > 0 else None


def pair_with_cues(path: str, cues: list[dict]) -> list[Text]:
    """All subtitles of the file with their cues. The number decides if both files have the same numbers or
    their times agree. A subtitle without a cue is dialogue of an unknown speaker."""
    subtitles, numbers, free = read_subtitles(path), written_numbers(path), {cue["n"]: cue for cue in cues}
    same_numbers = sorted(number for found in numbers.values() for number in found) == sorted(free)
    texts, alone, together = [], [], 0
    for subtitle in subtitles:
        written = numbers.get((round(subtitle.start, 3), round(subtitle.end, 3)))
        cue = free.get(written.pop(0) if written else subtitle.number)
        if not cue or not same_numbers and abs(cue["start"] - subtitle.start) > SAME_START:
            cue = nearest_cue(subtitle, free)
        if cue:
            del free[cue["n"]]
            together += abs(cue["start"] - subtitle.start) <= SAME_START
        else:
            alone.append(f"#{subtitle.number} ({clock(subtitle.start, 1)})")
            cue = {"n": -subtitle.number, "start": subtitle.start, "end": subtitle.end, "kind": "dialogue"}
        position = cue.get("position") or (subtitle.position if cue["kind"] in SPOKEN else BOTTOM)
        texts.append(Text(subtitle.number, subtitle.start, subtitle.end, subtitle.text, position, cue))
    if len(alone) > len(texts) / 2:
        fail(f"{path} does not fit the cues: {len(alone)} of {len(texts)} subtitles have none at their time")
    if together < len(texts) / 2:
        print(f"{together} of {len(texts)} subtitles start together with their cue. " + (
            "They were paired by number." if same_numbers else f"Do {path} and the cues belong together?"))
    if alone:
        print(f"{len(alone)} without a cue at their time, shown as plain dialogue: {', '.join(alone[:10])}")
    return texts
