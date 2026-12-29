"""ass_file.py -- writes an ASS file: a header, styles, and one or more events per subtitle.

Three layers lie on top of each other: black fields that hide original subtitles, half-transparent
backgrounds, and the texts. An event with \\p1 draws a rectangle; one with \\pos stands at a fixed point.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import floor
from pathlib import Path

from common.subtitles import ass_time
from common.system import write_file

from .layout import Box
from .settings import Look

HIDING, BACKGROUND, TEXT = 0, 1, 2      # layers, the lowest first
FIELD_STYLE = "Field"                   # style of rectangles
SHORTEST_WITH_FADE = 0.8                # seconds; a shorter text would be half transparent most of the time

STYLE_FIELDS = ("Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
                "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                "Alignment, MarginL, MarginR, MarginV, Encoding")
EVENT_FIELDS = "Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"


def blue_first(colour: str) -> str:
    """"FFE27A" -> "7AE2FF", the order of colours in ASS files."""
    return colour[4:6] + colour[2:4] + colour[0:2]


def moment(seconds: float) -> str:
    """Time rounded down to hundredths of a second. Rounded up, a text could miss the first frame of the
    original subtitle it covers, and that one would flash."""
    return ass_time(floor(seconds * 100 + 0.01) / 100)


def style_line(name: str, look: Look, family: str, font_size: int, margin: float, right_to_left: bool) -> str:
    """Definition of a style. Encoding -1 lets the player find the direction of writing by itself; the usual 1
    would put the full stop of an Arabic sentence on the wrong side."""
    edge = "&H00" + blue_first(look.outline_colour)         # the first two digits are transparency
    values = [name, family, font_size, "&H00" + blue_first(look.colour), "&H000000FF", edge, edge,
              -look.bold, -look.italic, 0, 0, 100, 100, 0, 0, 1, look.outline, look.shadow, 2, 20, 20,
              round(margin), -1 if right_to_left else 1]
    return "Style: " + ",".join(map(str, values))


@dataclass
class Event:
    """One line of the section [Events]."""
    layer: int
    start: float
    end: float
    style: str
    text: str
    speaker: str = ""

    def line(self) -> str:
        speaker = self.speaker.replace(",", " ")
        return (f"Dialogue: {self.layer},{moment(self.start)},{moment(self.end)},{self.style},{speaker},"
                f"0,0,0,,{self.text}")


def fade_tag(look: Look, seconds: float) -> str:
    """Tag for appearing and disappearing gently, for a text that lasts so many seconds."""
    milliseconds = round(look.fade * 1000)
    return f"\\fad({milliseconds},{milliseconds})" if milliseconds and seconds >= SHORTEST_WITH_FADE else ""


def rectangle(layer: int, start: float, end: float, box: Box, colour: str, opacity: float,
              fade: str = "") -> Event:
    """A filled rectangle. `opacity` is in percent."""
    left, top, right, bottom = (round(value) for value in (box.left, box.top, box.right, box.bottom))
    tags = "\\an7\\pos(0,0)" + (f"\\1c&H{blue_first(colour)}&" if colour != "000000" else "")
    tags += f"\\1a&H{round(255 * (1 - opacity / 100)):02X}&" if opacity < 100 else ""
    path = f"m {left} {top} l {right} {top} {right} {bottom} {left} {bottom}"
    return Event(layer, start, end, FIELD_STYLE, f"{{{tags}{fade}\\p1}}{path}")


def write_ass(path: Path, size: tuple[int, int], styles: list[str], events: list[Event]) -> Path:
    field_style = style_line(FIELD_STYLE, Look(colour="000000", outline=0), "Arial", 20, 0, False)
    in_time = sorted(events, key=lambda event: (event.start, event.layer, event.end))
    lines = ["[Script Info]", f"Title: {path.stem}", "ScriptType: v4.00+", f"PlayResX: {size[0]}",
             f"PlayResY: {size[1]}", "WrapStyle: 0", "ScaledBorderAndShadow: yes", "YCbCr Matrix: TV.709", "",
             "[V4+ Styles]", f"Format: {STYLE_FIELDS}", *styles, field_style, "",
             "[Events]", f"Format: {EVENT_FIELDS}", *(event.line() for event in in_time)]
    return write_file(path, "\n".join(lines) + "\n", bom=True)
