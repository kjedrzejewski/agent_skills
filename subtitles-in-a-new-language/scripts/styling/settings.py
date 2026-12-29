"""settings.py -- reads the style file: the defaults of assets/style.json, then the user's own file."""
from __future__ import annotations

import dataclasses
import json
import re
from dataclasses import dataclass
from pathlib import Path

from common.subtitles import read_text
from common.system import fail

DEFAULTS = Path(__file__).resolve().parents[2] / "assets" / "style.json"


@dataclass(frozen=True)
class Look:
    """How one kind of text is drawn: an entry of "styles". assets/style.json explains the fields."""
    size: float = 35
    colour: str = "FFFFFF"
    bold: bool = False
    italic: bool = False
    outline: float = 2.0
    outline_colour: str = "000000"
    shadow: float = 0
    background: float = 0
    background_colour: str = "000000"
    fade: float = 0


@dataclass
class Settings:
    """The whole style file."""
    speakers: dict[str, str]
    others: list[str]
    palette: list[str]
    font: str | None
    letter_size: dict[str, float]
    margin: float
    bars: dict[str, str] | None
    burned_in: str | None
    styles: dict[str, Look]


def read_json(path: Path) -> dict:
    if not path.is_file():
        fail(f"No such file: {path}")
    try:
        data = json.loads(read_text(path))
    except json.JSONDecodeError as error:
        fail(f"{path.name} is not valid JSON; line {error.lineno}: {error.msg}")
    return data if isinstance(data, dict) else fail(f"{path.name} should be a list of fields in braces")


def check_names(where: str, given: dict, known: list[str]) -> None:
    """A misspelled field would silently change nothing, so it stops the work."""
    for name in given:
        if name not in known:
            fail(f"{where}: unknown field \"{name}\" (known: {', '.join(known)})")


def read_colour(where: str, text: str) -> str:
    """"#ffe27a" or "FFE27A" -> "FFE27A"."""
    match = re.fullmatch(r"#?([0-9A-Fa-f]{6})", str(text))
    return match[1].upper() if match else fail(f"{where}: \"{text}\" is not a colour (expected RRGGBB)")


def read_look(name: str, fields: dict) -> Look:
    check_names(f"style \"{name}\"", fields, [field.name for field in dataclasses.fields(Look)])
    values = dict(fields)
    for key, value in fields.items():
        if "colour" in key:
            values[key] = read_colour(f"style \"{name}\"", value)
        elif not isinstance(value, (int, float)):
            fail(f"style \"{name}\": {key} should be a number, or true or false, not \"{value}\"")
    return Look(**values)


def read_settings(own_file: str | Path | None) -> Settings:
    """The defaults, changed by the fields of the user's file. A new style starts from the style "sign"."""
    data = read_json(DEFAULTS)
    own = read_json(Path(own_file)) if own_file else {}
    known = [name for name in data if name != "about"]
    check_names(str(own_file), {name: 0 for name in own if name != "about"}, known)
    styles, letter_size = dict(data["styles"]), data["letter_size"]
    for name, changes in own.pop("styles", {}).items():
        styles[name] = {**styles.get(name, styles["sign"]), **changes}
    data.update(own)
    data["letter_size"] = {**letter_size, **data["letter_size"]}
    check_names("bars", data["bars"] or {}, ["top", "bottom"])
    data["speakers"] = {name: read_colour(f"speaker {name}", colour)
                        for name, colour in data["speakers"].items()}
    for name in ("others", "palette"):
        data[name] = [read_colour(name, colour) for colour in data[name]]
        if not data[name]:
            fail(f"{name}: at least one colour is needed")
    data["styles"] = {name: read_look(name, fields) for name, fields in styles.items()}
    return Settings(**{name: data[name] for name in known})
