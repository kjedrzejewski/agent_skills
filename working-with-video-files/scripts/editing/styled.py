"""styled.py -- styled subtitles (ASS) taken apart, so that several files can become one.

  read_styled(path, width, height)     any subtitle file; plain text gets the style PLAIN
  resize(document, width, height)      positions and letters converted to another size of the picture
  join_styles(documents)               all styles together; equal names with different looks are told apart
  own_style(name, language, height)    the look of plain subtitles and of labels
  write_styled(path, …)                an ASS file

Nothing of an ASS file is lost on the way: layers, positions, effects and drawings stay as they are.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from common.languages import find_language
from common.media import parse_time
from common.requirements import font_for
from common.subtitles import ASS_TAG, Subtitle, ass_time, read_subtitles, read_text
from common.system import write_file


STYLE_FIELDS = ("Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
                "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                "Alignment, MarginL, MarginR, MarginV, Encoding").split(", ")
EVENT_FIELDS = "Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text".split(", ")
EMPTY_EVENT = dict.fromkeys(EVENT_FIELDS, "") | dict.fromkeys(["Layer", "MarginL", "MarginR", "MarginV"], "0")
# Styles for texts that bring none, for a picture 1080 lines high: white letters with a dark outline
PLAIN, LABEL = "Plain subtitles", "Corner label"
OWN_STYLES = {
    PLAIN: "{font},54,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2.6,1,2,60,60,50,1",
    LABEL: "{font},58,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,1.5,9,60,60,56,1",
}


@dataclass
class Styled:
    """An ASS file taken apart. Positions refer to a picture of the size `width` × `height`."""
    width: float
    height: float
    info: dict[str, str] = field(default_factory=dict)
    styles: dict[str, dict[str, str]] = field(default_factory=dict)         # name -> fields
    events: list[dict[str, str]] = field(default_factory=list)              # fields of "Dialogue" lines


# ---------------------------------------------------------------- reading

def _read_ass(text: str) -> Styled:
    section, fields = "", []
    info, styles, events = {}, {}, []
    for line in text.split("\n"):
        kind, _, rest = line.partition(":")
        if line.startswith("["):
            section = line.strip().lower()
        elif section == "[script info]" and rest and not line.startswith(";"):
            info[kind.strip()] = rest.strip()
        elif kind == "Format":
            fields = [name.strip() for name in rest.split(",")]
        elif kind == "Style" and fields:
            values = [value.strip() for value in rest.split(",", len(fields) - 1)]
            styles[values[0]] = dict(zip(fields, values))
        elif kind == "Dialogue" and fields:
            events.append(dict(zip(fields, rest.lstrip().split(",", len(fields) - 1))))
    width, height = float(info.get("PlayResX") or 0), float(info.get("PlayResY") or 0)
    if not width and not height:
        width, height = 384, 288                        # what the format prescribes when a file does not say
    return Styled(width or height * 4 / 3, height or width * 3 / 4, info, styles, events)


def visible_braces(text: str) -> str:
    """ASS hides text in braces, so ordinary ones have to be marked. Tags such as {\\an8} stay as they are."""
    marked = [re.sub(r"([{}])", r"\\\1", piece) for piece in ASS_TAG.split(text)]
    return "".join(piece + tag for piece, tag in zip(marked, [*ASS_TAG.findall(text), ""]))


def _ass_text(subtitle: Subtitle) -> str:
    """Text of an SRT or VTT subtitle in the notation of ASS: <i> becomes {\\i1}, and colours are kept."""
    def switch(tag: re.Match) -> str:
        return f"{{\\{tag[2].lower()}{0 if tag[1] else 1}}}"

    def colour(tag: re.Match) -> str:
        red, green, blue = re.findall("..", tag[1])
        return f"{{\\c&H{blue}{green}{red}&}}"

    text = re.sub(r"<(/?)([bius])>", switch, visible_braces(subtitle.text), flags=re.I)
    text = re.sub(r"<font[^>]*color=\"?#([0-9a-f]{6})[^>]*>", colour, text, flags=re.I)
    text = re.sub(r"</font>", r"{\\c}", text, flags=re.I)
    text = re.sub(r"</?(?:font|c|v|lang|ruby|rt)\b[^>]*>", "", text, flags=re.I)
    place = f"{{\\an{subtitle.position}}}" if subtitle.position != 2 and "\\an" not in text else ""
    return place + text.replace("\n", "\\N")


def read_styled(path: Path, width: float, height: float) -> Styled:
    """Any subtitle file. `width` and `height` are the size of the picture for files that have no layout."""
    text = read_text(path)
    if "[v4+ styles]" in text.lower():
        return _read_ass(text)
    events = [{"Start": ass_time(subtitle.start), "End": ass_time(subtitle.end), "Style": PLAIN,
               "Text": _ass_text(subtitle)} for subtitle in read_subtitles(path)]
    return Styled(width, height, events=events)


# ---------------------------------------------------------------- one size of the picture

def _number(value: float) -> str:
    """12.50 -> "12.5", 100.0 -> "100"."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _scaled_points(values: str, across: float, down: float) -> str:
    """A list of coordinates x, y, x, y… with anything between them, as in the commands of a drawing."""
    factors = [across, down]
    place = -1

    def scaled(number: re.Match) -> str:
        nonlocal place
        place += 1
        return _number(float(number[0]) * factors[place % 2])

    return re.sub(r"-?\d+(?:\.\d+)?", scaled, values)


def _scaled_tags(block: str, across: float, down: float) -> str:
    """A block of tags such as {\\pos(200,100)\\fs30}."""
    def position(tag: re.Match) -> str:
        name, values = tag[1], tag[2].split(",")
        points = 4
        if name.endswith("clip") and len(values) < 4:   # the outline of a drawing, perhaps after its scale
            return f"\\{name}({','.join([*values[:-1], _scaled_points(values[-1], across, down)])})"
        scaled = _scaled_points(",".join(values[:points]), across, down)
        return f"\\{name}({','.join([scaled, *values[points:]])})"          # \move ends with two times

    def size(tag: re.Match) -> str:
        factor = across if tag[1] in ("fsp", "xbord", "xshad") else down
        return f"\\{tag[1]}{_number(float(tag[2]) * factor)}"

    block = re.sub(r"\\(pos|move|org|i?clip)\(([^)]*)\)", position, block)
    return re.sub(r"\\(fs|fsp|[xy]?bord|[xy]?shad|pbo)(-?\d+(?:\.\d+)?)", size, block)


def _scaled_text(text: str, across: float, down: float) -> str:
    """Tags of a text, and drawings, which stand between {\\p1} and {\\p0}."""
    result, drawing = "", False
    for piece in re.split(r"(\{[^{}]*\})", text):
        if piece.startswith("{"):
            switches = re.findall(r"\\p(\d+)", piece)
            drawing = switches[-1] != "0" if switches else drawing
            piece = _scaled_tags(piece, across, down)
        elif drawing:
            piece = _scaled_points(piece, across, down)
        result += piece
    return result


def resize(document: Styled, width: float, height: float) -> None:
    """Convert a document to another size of the picture, so that it looks the same on it."""
    across, down = width / document.width, height / document.height
    if abs(across - 1) < 1e-6 and abs(down - 1) < 1e-6:
        return
    factors = {"Fontsize": down, "Outline": down, "Shadow": down, "MarginV": down,
               "Spacing": across, "MarginL": across, "MarginR": across}
    for entry in [*document.styles.values(), *document.events]:
        for name, factor in factors.items():
            if float(entry.get(name) or 0):
                scaled = float(entry[name]) * factor
                entry[name] = str(round(scaled)) if name.startswith("Margin") else _number(scaled)
    for event in document.events:
        event["Text"] = _scaled_text(event["Text"], across, down)
    document.width, document.height = width, height


# ---------------------------------------------------------------- one set of styles

def _rename_style(document: Styled, old: str, new: str) -> None:
    document.styles[new] = {**document.styles.pop(old), "Name": new}
    for event in document.events:
        if event.get("Style", "").lstrip("*") == old:
            event["Style"] = new
        event["Text"] = re.sub(rf"\\r{re.escape(old)}(?=[\\}}])", lambda _: f"\\r{new}", event["Text"])


def join_styles(documents: dict[str, Styled]) -> dict[str, dict[str, str]]:
    """The styles of all documents. A name that already means another look gets its source added."""
    joined: dict[str, dict[str, str]] = {}
    for source, document in documents.items():
        for name, style in list(document.styles.items()):
            if joined.get(name, style) != style:
                plain = re.sub(r"[^\w .-]", "", source)             # commas and brackets would end the name
                _rename_style(document, name, f"{name} - {plain}")
        joined |= document.styles
    return joined


def own_style(name: str, language: str, height: float) -> dict[str, str]:
    """One of OWN_STYLES in a font that has the letters of the language, for a picture of this height."""
    known = find_language(language) or find_language("en")
    font = font_for(known) or known.fonts[0]
    style = dict(zip(STYLE_FIELDS, [name, *OWN_STYLES[name].format(font=font).split(",")]))
    for size in ("Fontsize", "Outline", "Shadow", "MarginL", "MarginR", "MarginV"):
        style[size] = _number(float(style[size]) * height / 1080)
    return style


# ---------------------------------------------------------------- writing

def write_styled(path: Path, info: dict[str, str], styles: dict[str, dict[str, str]],
                 events: list[dict[str, str]]) -> None:
    """Write an ASS file. The events are put in the order of their times."""
    ordered = sorted(events, key=lambda event: parse_time(event["Start"]))
    write_file(path, "\n".join([
        "[Script Info]",
        *(f"{name}: {value}" for name, value in info.items()),
        "",
        "[V4+ Styles]",
        f"Format: {', '.join(STYLE_FIELDS)}",
        *("Style: " + ",".join(style.get(name, "0") for name in STYLE_FIELDS) for style in styles.values()),
        "",
        "[Events]",
        f"Format: {', '.join(EVENT_FIELDS)}",
        *("Dialogue: " + ",".join((EMPTY_EVENT | event)[name] for name in EVENT_FIELDS) for event in ordered),
        ""]))
