"""subtitles.py -- SRT, VTT and ASS/SSA files: reading, writing, markup.

  read_subtitles(file)              -> list of Subtitle (times, text, style, position), sorted by time
  write_srt / write_vtt(file, …)    complete files only
  plain_text(text)                  the words alone, without {\\an8}, <i>, <font …>
  flatten(subtitles)                no two subtitles at the same time (MP4 needs this)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

from .system import fail, write_file

TIME = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{1,2})[,.](\d{1,3})")
ASS_TAG = re.compile(r"\{[^{}]*\\[^{}]*\}")                 # {\an8}, {\i1\c&HFFFFFF&}; ordinary {braces} stay
HTML_TAG = re.compile(r"</?(?:b|i|u|s|c|v|font|ruby|rt|lang)\b[^>]*>|<\d[\d:.]*>", re.I)
BOTTOM, TOP = 2, 8                                          # positions as on a numeric keypad


@dataclass
class Subtitle:
    """One subtitle, visible from `start` to `end` (seconds). `position` follows the numeric keypad: 2 bottom, 8 top."""
    start: float
    end: float
    text: str
    style: str = ""
    position: int = BOTTOM
    number: int = 0         # place in the file, from 1
    name: str = ""          # who speaks, if an ASS file says so


# ---------------------------------------------------------------- times

def _seconds(text: str) -> float:
    match = TIME.search(text)
    if not match:
        raise ValueError(text)
    hours, minutes, seconds = int(match[1] or 0), int(match[2]), int(match[3])
    return hours * 3600 + minutes * 60 + seconds + int(match[4].ljust(3, "0")) / 1000


def srt_time(seconds: float) -> str:
    """3.5 -> "00:00:03,500"."""
    ms = max(0, round(seconds * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def ass_time(seconds: float) -> str:
    """3.5 -> "0:00:03.50" (ASS counts hundredths of a second)."""
    cs = max(0, round(seconds * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


# ---------------------------------------------------------------- markup

def plain_text(text: str) -> str:
    """The words of a subtitle without position and style markup."""
    return HTML_TAG.sub("", ASS_TAG.sub("", text)).strip()


def position_of(text: str) -> int:
    """Position from the first {\\anN} tag; without one, bottom centre."""
    match = re.search(r"\\an([1-9])", text)
    return int(match[1]) if match else BOTTOM


# ---------------------------------------------------------------- reading

def read_text(path: str | Path, encoding: str = "") -> str:
    """The text of a file, with line ends as \\n. UTF-8 and UTF-16 are recognised; for an old file in another
    encoding (cp1250, cp1251, gb18030, shift_jis…) give its name, otherwise Western European is assumed."""
    raw = Path(path).read_bytes()
    if encoding:
        text = raw.decode(encoding, "replace")
    elif raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _read_srt_or_vtt(text: str) -> list[Subtitle]:
    """The two formats differ in the header and in settings after the time, so one reader serves both."""
    result = []
    for block in re.split(r"\n[ \t]*\n", text.strip()):
        lines = block.split("\n")
        timing = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if timing is None:
            continue
        left, _, right = lines[timing].partition("-->")
        try:
            start, end = _seconds(left), _seconds(right)
        except ValueError:
            continue
        content = "\n".join(line.rstrip() for line in lines[timing + 1:]).strip()
        at_top = re.search(r"\bline:(?:[0-3]?\d%|[0-3]\b)", right)
        if content:
            result.append(Subtitle(start, end, content, position=TOP if at_top else position_of(content)))
    return result


def _read_ass(text: str) -> list[Subtitle]:
    """"Dialogue:" lines. Field order comes from "Format:" of [Events], the default position from the style."""
    event_fields = ["layer", "start", "end", "style", "name", "marginl", "marginr", "marginv", "effect", "text"]
    style_fields: list[str] = []
    style_positions: dict[str, int] = {}
    result = []
    section = ""
    for line in text.split("\n"):
        if line.startswith("["):
            section = line.strip().lower()
        elif line.startswith("Format:"):
            names = [name.strip().lower() for name in line[7:].split(",")]
            if section == "[events]":
                event_fields = names
            else:
                style_fields = names
        elif line.startswith("Style:") and "alignment" in style_fields:
            values = [value.strip() for value in line[6:].split(",")]
            style_positions[values[0]] = int(values[style_fields.index("alignment")] or BOTTOM)
        elif line.startswith("Dialogue:"):
            values = line[9:].split(",", len(event_fields) - 1)
            if len(values) < len(event_fields):
                continue
            event = dict(zip(event_fields, values))
            content = re.sub(r"\\[Nn]", "\n", event["text"]).replace("\\h", " ").strip()
            if re.search(r"\\p[1-9]", content) or not plain_text(content):
                continue                                    # a vector drawing or an empty line, not text
            style = event["style"].strip().lstrip("*")
            position = position_of(content) if "\\an" in content else style_positions.get(style, BOTTOM)
            speaker = event.get("name", event.get("actor", "")).strip()
            result.append(Subtitle(_seconds(event["start"]), _seconds(event["end"]), content, style, position,
                                   name=speaker))
    return result


def read_subtitles(path: str | Path, encoding: str = "", may_be_empty: bool = False) -> list[Subtitle]:
    """Subtitles from an SRT, VTT, ASS or SSA file, in order of time and numbered from 1. Those that begin
    together stay in the order of the file, so that their numbers do not depend on where they end.

    A file without any is an error, unless `may_be_empty`: a track may hold only drawings, for example."""
    path = Path(path)
    if not path.is_file():
        fail(f"No such file: {path}")
    text = read_text(path, encoding)
    is_ass = re.search(r"^\[(Script Info|Events|V4)", text, re.M | re.I)
    found = _read_ass(text) if is_ass else _read_srt_or_vtt(text)
    if not found and text.strip() and not may_be_empty:
        fail(f"No subtitles recognised in {path.name} (supported: SRT, VTT, ASS, SSA)")
    found.sort(key=lambda s: s.start)
    return [replace(s, number=i) for i, s in enumerate(found, 1)]


# ---------------------------------------------------------------- writing

def _with_position(subtitle: Subtitle) -> str:
    if subtitle.position == BOTTOM or "\\an" in subtitle.text:
        return subtitle.text
    return f"{{\\an{subtitle.position}}}{subtitle.text}"


def write_srt(path: str | Path, subtitles: list[Subtitle]) -> Path:
    """Write SRT. Positions other than bottom centre become {\\anN}, which most players understand."""
    blocks = [f"{i}\n{srt_time(s.start)} --> {srt_time(s.end)}\n{_with_position(s)}\n"
              for i, s in enumerate(subtitles, 1)]
    return write_file(path, "\n".join(blocks))


def write_vtt(path: str | Path, subtitles: list[Subtitle]) -> Path:
    """Write WebVTT for web browsers: text, italics, and top or bottom position."""
    blocks = ["WEBVTT\n"]
    for s in subtitles:
        times = f"{srt_time(s.start)} --> {srt_time(s.end)}".replace(",", ".")
        blocks.append(f"{times}{' line:10%' if s.position >= 7 else ''}\n{ASS_TAG.sub('', s.text)}\n")
    return write_file(path, "\n".join(blocks))


def flatten(subtitles: list[Subtitle], dash: str = "– ") -> list[Subtitle]:
    """The same content with no overlaps: subtitles shown together become one, the upper one first.

    Two people talking at once get dashes, so the viewer can tell the lines apart."""
    bounds = sorted({t for s in subtitles for t in (s.start, s.end)})
    result: list[Subtitle] = []
    for start, end in zip(bounds, bounds[1:]):
        active = [s for s in subtitles if s.start < end - 1e-6 and s.end > start + 1e-6]
        if not active:
            continue
        active.sort(key=lambda s: (s.position < 7, s.start))
        several_speakers = sum(s.position < 7 for s in active) >= 2
        text = "\n".join((dash if several_speakers and s.position < 7 else "") + plain_text(s.text) for s in active)
        if result and result[-1].text == text and abs(result[-1].end - start) < 1e-6:
            result[-1].end = end
        else:
            result.append(Subtitle(start, end, text, number=len(result) + 1))
    return result
