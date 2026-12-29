"""reading_time.py -- how long a cue may stay on the screen, and how much can be read in that time.

A translation is often longer than the original. A cue may therefore stay a little longer than the speech, but
never into the next text at the same place. All languages get the same times, so the longest text decides.
"""
from __future__ import annotations

from common.languages import Language, language, text_length
from cue_parts.cue_file import PICTURE_KINDS, to_subtitles

LINGER = 1.0                # s; so much longer than the speech
LINGER_IN_PICTURE = 0.4     # s; less for signs and captions, which would hang over the next shot
GAP = 0.08                  # s between two subtitles, so that the viewer notices the change


def latest_ends(cues: list[dict]) -> dict[int, float]:
    """Until when each cue may stay on the screen at most, by number."""
    shown, ends = to_subtitles(cues), {}
    for i, (cue, subtitle) in enumerate(zip(cues, shown)):
        at_top = subtitle.position >= 7
        following = next((other.start for other in shown[i + 1:]
                          if other.start > cue["start"] + 0.01 and (other.position >= 7) == at_top), None)
        latest = cue["end"] + (LINGER_IN_PICTURE if cue["kind"] in PICTURE_KINDS else LINGER)
        if following is not None:
            latest = min(latest, following - GAP)
        ends[cue["n"]] = max(cue["end"], latest)
    return ends


def readable_characters(seconds: float, targets: list[Language]) -> str:
    """"36 / 42": characters that can be read in the time, one number for each language. Empty when there is
    time for two full lines anyway."""
    limits = [int(seconds * lang.reading) for lang in targets]
    if all(limit >= 2 * lang.line for limit, lang in zip(limits, targets)):
        return ""
    return " / ".join(map(str, limits))


def ends_for_reading(cues: list[dict], texts: dict[str, dict[int, str]]) -> dict[int, float]:
    """The end of every cue: later than in cues.json where one of the translations needs more time.
    `texts`: language -> number of the cue -> translation."""
    latest, ends = latest_ends(cues), {}
    for cue in cues:
        needed = max(text_length(by_number[cue["n"]], language(code)) / language(code).reading
                     for code, by_number in texts.items())
        ends[cue["n"]] = round(max(cue["end"], min(cue["start"] + needed, latest[cue["n"]])), 3)
    return ends
