"""corrections.py -- rows of text tables that change cues: fixes, texts from the picture, speakers.

  read_rows(path)              a text table with the sections listed in FORMATS
  apply(cues, table, names)    carry out the rows of these sections; all of them or, with a mistake, none
"""
from __future__ import annotations

from pathlib import Path

from common.media import clock, parse_time
from common.system import fail

from .cue_file import KINDS, PICTURE_KINDS, as_field, numbers_in, read_table

FORMATS = {                 # section: (the fields of a row, how many of them are needed)
    "text": ("n | text", 2),
    "time": ("n | start | end", 3),
    "delete": ("n | reason", 1),
    "add": ("start | end | kind | text", 4),
    "fields": ("n | field=value | field=value …", 2),
    "screen": ("start | end | kind | left,top,right,bottom | text", 5),
    "speakers": ("n | speaker | m, f or ? | to whom | tone | note", 2),
}
SETTABLE = ("kind", "speaker", "gender", "to", "tone", "position", "box", "ad", "device", "style",
            "note")
GENDERS = {"m": "m", "male": "m", "f": "f", "female": "f", "?": "?", "": "?"}
YES_NO = {"yes": True, "true": True, "1": True, "no": False, "false": False, "0": False, "": False}


# ---------------------------------------------------------------- values

def _kind(text: str) -> str:
    if text not in KINDS:
        raise ValueError(f"unknown kind \"{text}\" (known: {', '.join(KINDS)})")
    return text


def _gender(text: str) -> str:
    if text.lower() not in GENDERS:
        raise ValueError(f"gender \"{text}\": expected m, f or ?")
    return GENDERS[text.lower()]


def _position(text: str) -> int:
    if len(text) != 1 or text not in "123456789":
        raise ValueError("position is a key of the numeric keypad: 2 bottom, 8 top")
    return int(text)


def _yes_no(text: str) -> bool:
    if text.lower() not in YES_NO:
        raise ValueError(f"\"{text}\": expected yes or no")
    return YES_NO[text.lower()]


def _box(text: str) -> list[float]:
    """"10.5,80,60.2,88" -> place in the picture in %; empty when it is not known."""
    if text in ("", "-"):
        return []
    try:
        left, top, right, bottom = (float(value) for value in text.split(","))
    except ValueError:
        raise ValueError(f"\"{text}\" is not a place in the picture (left,top,right,bottom in %)") from None
    if not (0 <= left < right <= 100 and 0 <= top < bottom <= 100):
        raise ValueError(f"\"{text}\": left < right and top < bottom have to lie between 0 and 100")
    return [left, top, right, bottom]


VALUES = {"kind": _kind, "gender": _gender, "position": _position, "box": _box,
          "ad": _yes_no, "device": _yes_no}                 # other fields take the text as it is


# ---------------------------------------------------------------- finding cues

def _find(cues: list[dict], field: str) -> list[dict]:
    """The cues named in the first field of a row: one or a range."""
    wanted = numbers_in(field)
    found = [cue for cue in cues if cue["n"] in wanted]
    if not found:
        raise ValueError(f"there is no cue {field}")
    return found


def _find_one(cues: list[dict], field: str) -> dict:
    if len(numbers_in(field)) > 1:
        raise ValueError("a range of cues is not possible here")
    return _find(cues, field)[0]


# ---------------------------------------------------------------- one action for every section
# Each takes the cues and the fields of a row, changes the cues, and returns a line that says what it did.

def _fix_text(cues: list[dict], number: str, text: str) -> str:
    """Correct a text. The first reading is kept in the sources, so a correction can be checked later."""
    cue = _find_one(cues, number)
    if not text:
        raise ValueError("the text is empty; to remove a cue use the section \"# delete\"")
    if text != cue["text"]:
        cue.setdefault("sources", {}).setdefault("base", cue["text"])
        cue["text"] = text
    return f"#{cue['n']} {text}"


def _fix_time(cues: list[dict], number: str, start: str, end: str) -> str:
    cue = _find_one(cues, number)
    cue["start"], cue["end"] = parse_time(start), parse_time(end)
    if not cue["start"] < cue["end"]:
        raise ValueError("ends before it starts")
    return f"#{cue['n']} {clock(cue['start'], 2)}-{clock(cue['end'], 2)}"


def _delete(cues: list[dict], numbers: str, reason: str = "") -> str:
    """Remove cues. When a growing file of fixes is applied again, some are not there any more."""
    found = [cue for cue in cues if cue["n"] in numbers_in(numbers)]
    for cue in found:
        cues.remove(cue)
    texts = ", ".join(f"#{cue['n']} {cue['text']}" for cue in found) or f"{numbers} is not there (any more)"
    return texts + (f" ({reason})" if reason else "")


def _add(cues: list[dict], start: str, end: str, kind: str, text: str, box: str = "") -> str:
    """Add a cue, unless it is there from an earlier run of the same fixes."""
    if not text:
        raise ValueError("has no text")
    cue = {"n": max((cue["n"] for cue in cues), default=0) + 1, "start": parse_time(start),
           "end": parse_time(end), "text": text, "kind": _kind(kind), "box": _box(box)}
    if not cue["start"] < cue["end"]:
        raise ValueError("ends before it starts")
    if any((c["start"], c["end"], c["text"]) == (cue["start"], cue["end"], text) for c in cues):
        return f"there already: {clock(cue['start'], 2)} {text}"
    cues.append(cue)
    return f"#{cue['n']} {clock(cue['start'], 2)} {text}"


def _add_from_picture(cues: list[dict], start: str, end: str, kind: str, box: str, text: str) -> str:
    return _add(cues, start, end, kind, text, box)


def _set_fields(cues: list[dict], numbers: str, *settings: str) -> str:
    """Set or clear ("field=") single fields of one cue or of a range."""
    found = _find(cues, numbers)
    for setting in settings:
        name, equals, text = (part.strip() for part in setting.partition("="))
        if not equals or name not in SETTABLE:
            raise ValueError(f"\"{setting}\": expected field=value with one of {', '.join(SETTABLE)}")
        for cue in found:
            cue[name] = VALUES.get(name, str)(text)
    return f"#{numbers.lstrip('#')} {', '.join(settings)}"


def _set_speaker(cues: list[dict], numbers: str, speaker: str, gender: str = "?", to: str = "",
                 tone: str = "", note: str = "") -> str:
    """Who says one cue or a range. Texts from the picture inside the range have no speaker."""
    tone = "" if tone == "neutral" else tone
    for cue in _find(cues, numbers):
        if cue["kind"] in PICTURE_KINDS:
            continue
        cue.update(speaker=speaker or "?", gender=_gender(gender), to=to, tone=tone)
        if note and note not in cue.get("note", ""):
            cue["note"] = "; ".join(filter(None, [cue.get("note"), note]))
    return f"#{numbers.lstrip('#')} {speaker}"


ACTIONS = {"text": _fix_text, "time": _fix_time, "delete": _delete, "add": _add, "fields": _set_fields,
           "screen": _add_from_picture, "speakers": _set_speaker}


# ---------------------------------------------------------------- whole tables

def read_rows(path: str | Path) -> dict[str, list[list[str]]]:
    """A text table; the last field of a row takes the rest of the line, except in "# fields"."""
    limits = {name: example.count("|") + 1 for name, (example, _) in FORMATS.items() if name != "fields"}
    return read_table(path, limits)


def apply(cues: list[dict], table: dict[str, list[list[str]]],
          names: tuple[str, ...]) -> dict[str, list[str]]:
    """Carry out all rows of the sections `names`; returns what has been done, by section.

    With a mistake in any row the program stops before anything is saved, and lists all mistakes at once."""
    done: dict[str, list[str]] = {}
    problems = []
    for name, rows in table.items():
        if name == "notes":
            continue
        if name not in names:
            title = f"unknown section \"# {name}\"" if name else "rows before the first section"
            problems.append(f"{title}; known: # {', # '.join(names)}, # notes")
            continue
        example, needed = FORMATS[name]
        for row in rows:
            try:
                if len(row) < needed:
                    raise ValueError(f"expected {example}")
                done.setdefault(name, []).append(ACTIONS[name](cues, *row))
            except ValueError as problem:
                problems.append(f"# {name}: {' | '.join(map(as_field, row))}: {problem}")
    if problems:
        fail("Nothing has been changed, because some rows need correcting:\n  " + "\n  ".join(problems))
    return done
