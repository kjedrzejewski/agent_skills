"""drafting.py -- the first version of script.txt, made from the subtitles.

Subtitles are divided for the eye, a voice needs whole utterances. So the draft
  - joins lines into sentences: a line without a full stop at its end goes on in the next one;
  - marks sentences of the same speaker with "+", if cues.json says who speaks;
  - leaves out songs, sounds in brackets and texts on the picture that appear during dialogue;
  - starts a new scene where the film is quiet for a while or a recording would get too long;
  - takes over scenes whose subtitles are the same as in a voice-over made earlier (returning.py).
It is only a beginning: the text still has to be rewritten for speaking and shortened to the room there is.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from common.languages import Language
from common.media import clock
from common.subtitles import Subtitle, plain_text
from common.system import fail

from .project import counted
from .returning import Group
from .script import ON_PICTURE, TAG, spoken, tokens

SENTENCE_END = re.compile(r"[.!?…。！？｡؟۔।]['\"”»›」』）)]*$")
BRACKETED = re.compile(r"^[(（【].*[)）】]$", re.S)              # (door slams)
MUSIC = re.compile(r"^[♪♫#]|[♪♫]$")
DASH = re.compile(r"^[-–—‐]\s*", re.M)                      # "- Where?\n- Here.": two people in one subtitle

PUNCTUATED = 0.3        # share of lines with a full stop that shows whether the subtitles use them at all
JOIN_GAP = 2.0          # [s] lines farther apart never belong to one sentence
SCENE_GAP = 12.0        # [s] silence that always ends a scene
SHORT_GAP = 5.0         # [s] silence that ends a scene when it is long enough already
LONG_ENOUGH = 35.0      # [s] of speech: a voice needs about this much to flow
TOO_LONG = 70.0         # [s] of speech: one bad word means recording all of it again

LEGEND = """\
# == S01 {{voice=...}} about    a scene = one recording, 30 to 100 s of speech, divided in a natural pause
# 12-13 | text                subtitle lines | what the voice says
# +14 | [calm] text           the same person goes on, without a pause in the recording; [tone] only where the
#                             mood changes, and not at the beginning of a scene
# 15@83.5 | text              own start time instead of the start of line 15
# - 16 | reason               a line the voice does not read
# x 17 | text                 stays in the recording but not in the film (for a badly spoken sentence)
# "room for N": characters the voice can say before the next sentence, at {rate:g} characters per second
"""


@dataclass
class Line:
    """A subtitle, with what cues.json knows about it."""
    number: int
    start: float
    end: float
    position: int                   # on the screen, as on a numeric keypad: 2 = bottom, 8 = top
    shown: str                      # the subtitle as it is shown
    text: str                       # the part of it that can be spoken
    kind: str = "dialogue"
    speaker: str = ""
    tone: str = ""
    source: str = ""                # the same line in the original language
    ad: bool = False
    unread: str = ""                # why the voice leaves it out


# ---------------------------------------------------------------- lines

def _line(subtitle: Subtitle) -> Line:
    """The text to be spoken has no [notes], no dashes of a dialogue and no line breaks."""
    shown = plain_text(subtitle.text)
    text = DASH.sub("", TAG.sub(" ", shown).strip())
    return Line(subtitle.number, subtitle.start, subtitle.end, subtitle.position, " ".join(shown.split()),
                " ".join(text.split()), kind="song" if MUSIC.search(shown) else "dialogue")


def read_lines(subtitles: list[Subtitle], cues_file: Path | None) -> list[Line]:
    """Subtitles with speakers, tone and kind from cues.json, matched by number."""
    cues = {}
    if cues_file:
        if not cues_file.is_file():
            fail(f"No such file: {cues_file}")
        cues = {cue["n"]: cue for cue in json.loads(cues_file.read_text(encoding="utf-8"))["cues"]}
    lines, strangers = [], []
    for subtitle in subtitles:
        line, cue = _line(subtitle), cues.get(subtitle.number)
        if cue and abs(cue["start"] - subtitle.start) < 1.0:
            line.kind, line.source = cue["kind"], " ".join(cue["text"].split())
            line.speaker, line.tone = cue.get("speaker") or "", cue.get("tone") or ""
            line.ad = bool(cue.get("ad"))
        elif cues:
            strangers.append(subtitle.number)
        lines.append(line)
    if strangers:
        print(f"Note: {counted(len(strangers), 'subtitle')} without a cue of the same number and time, "
              f"e.g. #{strangers[0]}")
    for line in lines:
        line.unread = _why_unread(line, lines)
    return lines


def _why_unread(line: Line, lines: list[Line]) -> str:
    if line.kind == "song":
        return "song"
    if not tokens(line.text) or BRACKETED.match(line.text):
        return "nothing to say"
    if line.kind in ON_PICTURE and any(other.kind == "dialogue" and other.start < line.end - 0.2
                                       and other.end > line.start + 0.2 for other in lines):
        return "text on the picture during dialogue"
    return ""


# ---------------------------------------------------------------- sentences and scenes

def join_lines(lines: list[Line]) -> list[list[Line]]:
    """Lines that form one sentence. Subtitles without full stops (usual in some languages) are not joined,
    because nothing shows where a sentence ends."""
    ends = [bool(SENTENCE_END.search(line.text)) for line in lines]
    punctuated = sum(ends) > PUNCTUATED * len(lines)
    groups: list[list[Line]] = []
    for line in lines:
        before = groups[-1][-1] if groups else None
        if (before and punctuated and not SENTENCE_END.search(before.text)
                and line.start - before.end <= JOIN_GAP and line.speaker == before.speaker
                and line.position == before.position and not {line.kind, before.kind} & set(ON_PICTURE)):
            groups[-1].append(line)
        else:
            groups.append([line])
    return groups


def _runs(group: list[Line]) -> list[list[Line]]:
    """A sentence interrupted by a line that is not read becomes two rows, as a row is a range of numbers."""
    runs = [[group[0]]]
    for before, line in zip(group, group[1:]):
        if line.number == before.number + 1:
            runs[-1].append(line)
        else:
            runs.append([line])
    return runs


def _starts_scene(before: Line, line: Line, seconds: float) -> bool:
    quiet = line.start - before.end
    return (quiet > SCENE_GAP or line.ad != before.ad or seconds > TOO_LONG
            or (seconds > LONG_ENOUGH and quiet > SHORT_GAP))


def draft(lines: list[Line], lang: Language, film_end: float, returning: list[Group] = ()) -> str:
    """The text of script.txt. `returning`: scenes taken over from other films, which stay as they are."""
    waiting, taken = list(returning), {number for group in returning for number in group.lines_here}
    groups = join_lines([line for line in lines if not line.unread and line.number not in taken])
    rows = [LEGEND.format(rate=lang.speaking)]
    scenes, seconds, before = 0, 0.0, None
    for number, group in enumerate(groups):
        first = group[0]
        while waiting and waiting[0].here < first.number:
            scenes, before = scenes + 1, None
            rows += waiting.pop(0).rows(f"S{scenes:02d}")
        goes_on = bool(before and first.speaker and first.speaker == before.speaker
                       and first.start - before.end <= JOIN_GAP)
        if before is None or _starts_scene(before, first, seconds):
            scenes, seconds, goes_on = scenes + 1, 0.0, False
            rows.append(f"\n== S{scenes:02d}")
        until = min([film_end, *(following[0].start for following in groups[number + 1:number + 2]),
                     *(lines[back.here - 1].start for back in waiting[:1])])
        rows.append(_comment(group, until, lang))
        for run in _runs(group):
            numbers = f"{run[0].number}-{run[-1].number}" if len(run) > 1 else str(run[0].number)
            text = " ".join(line.text for line in run)
            rows.append(f"{'+' if goes_on else ''}{numbers} | {text}")
            seconds += len(spoken(text)) / lang.speaking
            goes_on = True
        before = group[-1]
    for scenes, back in enumerate(waiting, scenes + 1):
        rows += back.rows(f"S{scenes:02d}")
    rows.append("")
    rows += [f"- {line.number} | {line.unread}: {line.shown[:60]}" for line in lines
             if line.unread and line.number not in taken]
    return "\n".join(rows).rstrip() + "\n"


def _comment(group: list[Line], until: float, lang: Language) -> str:
    """What the author of the script needs to know: when, how much room, who, how, what the original says."""
    first = group[0]
    room = max(0.0, until - first.start) * lang.speaking
    when = f"{clock(first.start, 1)}-{clock(group[-1].end, 1)}, room for {room:.0f}"
    who = ", ".join(filter(None, (first.speaker, first.tone, first.kind if first.kind != "dialogue" else "")))
    original = " ".join(line.source for line in group).strip()
    return "# " + " | ".join(filter(None, (when, who, original)))
