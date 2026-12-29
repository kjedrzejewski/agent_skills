"""cue_file.py -- cues.json and text tables, and what every tool needs to know about a cue.

  load, save                  cues.json
  read_table                  text tables: the answers of people and agents
  heading, utterances         who speaks to whom; cues that belong together
  to_subtitles                subtitles with the numbers, times and places of the cues

The header of cues.py describes both formats.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterator

from common.languages import SCRIPTS_WITHOUT_SPACES, script_of
from common.subtitles import BOTTOM, TOP, Subtitle, read_text
from common.system import fail, write_file

VERSION = 1
KINDS = ("dialogue", "song", "title", "card", "sign", "name")
PICTURE_KINDS = ("title", "card", "sign", "name")           # text seen in the picture; nobody says it
REQUIRED = {"n": int, "start": (int, float), "end": (int, float), "text": str, "kind": str}
FIELDS = (*REQUIRED, "speaker", "gender", "to", "tone", "position", "box", "ad", "device", "style", "f0",
          "sources", "note")                                # their order in the file
LONG_PAUSE = 3.0            # s; after a longer silence the same person starts a new utterance


# ---------------------------------------------------------------- cues.json

def by_time(cue: dict) -> tuple:
    """Sorting key of cues."""
    return cue["start"], cue["end"], cue["n"]


def _problems(cues: list[dict]) -> list[str]:
    """What is wrong with the cues, in words: the file may have been edited by hand."""
    problems, seen = [], set()
    for place, cue in enumerate(cues, 1):
        name = f"cue {cue.get('n', '?')} (row {place})"
        wrong = [field for field, kind in REQUIRED.items() if not isinstance(cue.get(field), kind)]
        if wrong:
            problems.append(f"{name}: missing or of a wrong type: {', '.join(wrong)}")
            continue
        if cue["kind"] not in KINDS:
            problems.append(f"{name}: unknown kind \"{cue['kind']}\" (known: {', '.join(KINDS)})")
        if not cue["start"] < cue["end"]:
            problems.append(f"{name}: ends before it starts")
        if cue["n"] in seen:
            problems.append(f"{name}: the number is used twice")
        seen.add(cue["n"])
    return problems


def load(path: str | Path) -> dict:
    """Read cues.json: {"version", "video", "language", "cues": [cue, …]}, with the cues in order of time."""
    path = Path(path)
    if not path.is_file():
        fail(f"No such file: {path}")
    try:
        document = json.loads(read_text(path))
        cues = document["cues"]
    except json.JSONDecodeError as error:
        fail(f"{path.name} is not valid JSON; line {error.lineno}: {error.msg}")
    except (KeyError, TypeError):
        fail(f"{path.name} has no list \"cues\", so it is not a file made by cues.py")
    if document.get("version", VERSION) > VERSION:
        fail(f"{path.name} was made by a newer version of these tools")
    if not document.get("language"):
        fail(f"{path.name} does not say its language; add for example \"language\": \"ja\" in the first line")
    problems = _problems(cues)
    if problems:
        fail(f"{path.name} needs correcting:\n  " + "\n  ".join(problems[:20]))
    cues.sort(key=by_time)
    return document


def _tidy(cue: dict) -> dict:
    """Known fields in a fixed order, then any others; empty fields and default values are left out."""
    order = [*FIELDS, *(name for name in cue if name not in FIELDS)]
    result = {name: cue[name] for name in order
              if name in REQUIRED or cue.get(name) not in (None, "", False, [], {})}
    result["start"], result["end"] = round(cue["start"], 3), round(cue["end"], 3)
    if result.get("position") == BOTTOM:
        del result["position"]
    return result


def save(path: str | Path, document: dict) -> Path:
    """Write cues.json with one cue per line, so that version control shows which cues have changed."""
    head = {**document, "version": VERSION}
    del head["cues"]
    first = {name: head.pop(name) for name in ("version", "video", "language") if name in head}
    rows = [json.dumps(_tidy(cue), ensure_ascii=False) for cue in sorted(document["cues"], key=by_time)]
    head_text = json.dumps({**first, **head}, ensure_ascii=False)[:-1]
    return write_file(path, f"{head_text},\n \"cues\": [\n  " + ",\n  ".join(rows) + "\n ]}\n")


def film_of(cues_file: str | Path, document: dict, other: str | None = None) -> Path | None:
    """The film the cues belong to, or None when it is not known. "video" is relative to cues.json."""
    name = other or document.get("video")
    if not name:
        return None
    film = Path(other) if other else Path(cues_file).resolve().parent / name
    if not film.is_file():
        fail(f"The film is not here: {film}\nGive its present place with --video.")
    return film


def refuse_to_overwrite(path: str | Path, allowed: bool) -> None:
    """Stop when a result exists, unless the user agreed to replace it."""
    if Path(path).exists() and not allowed:
        fail(f"{path} exists already. Add --overwrite to replace it.")


def keep_first_version(path: str | Path) -> None:
    """Before subtitles in the language of the film are replaced for the first time, keep them as
    movie.ja.old.srt: the work often began with a file of the same name, which may exist nowhere else."""
    path = Path(path)
    copy = path.with_name(f"{path.stem}.old{path.suffix}")
    if path.exists() and not copy.exists():
        write_file(copy, path.read_bytes())
        print(f"The earlier {path.name} has been kept as {copy.name}")


# ---------------------------------------------------------------- text tables

SECTION = re.compile(r"#+\s*([^\d\s#].*)")      # "# text"; but "#12 | …" is a row, copied from a sheet


def read_table(path: str | Path, fields: int | dict[str, int] | None = None) -> dict[str, list[list[str]]]:
    """Sections of a text table: {"text": [["12", "first line\\nsecond line"], …], …}.

    `fields`: how many fields a row has, for the whole file or by section name. The last field then takes the
    rest of the line, so a text may contain a bar of its own. Rows before the first section are under ""."""
    if not Path(path).is_file():
        fail(f"No such file: {path}")
    sections: dict[str, list[list[str]]] = {}
    name = ""
    for line in map(str.strip, read_text(path).split("\n")):
        if not line or line.startswith(("//", "```")):
            continue
        header = SECTION.fullmatch(line)
        if header:
            name = header[1].strip().lower()
            sections.setdefault(name, [])
            continue
        limit = fields.get(name) if isinstance(fields, dict) else fields
        row = re.split(r"\s*\|\s*", line, maxsplit=limit - 1 if limit else 0)
        sections.setdefault(name, []).append([_from_field(field) for field in row])
    return sections


def as_field(text: object) -> str:
    """One field of a table: a line break becomes "\\n"."""
    return str(text).replace("\n", "\\n")


def _from_field(text: str) -> str:
    """The reverse, also for a text copied from a Markdown table, where a bar is written as "\\|"."""
    return text.replace("\\n", "\n").replace("\\|", "|").strip()


def numbers_in(field: str) -> range:
    """Cue numbers in the first field of a row: "12", "#12" or a range "12-15"."""
    match = re.fullmatch(r"#?(\d+)(?:\s*[-–]\s*#?(\d+))?", field.strip())
    if not match:
        raise ValueError(f"\"{field}\" is not a cue number")
    return range(int(match[1]), int(match[2] or match[1]) + 1)


# ---------------------------------------------------------------- text and heading of a cue

def one_line(text: str) -> str:
    """The text without line breaks. Scripts without spaces are joined directly, others with a space."""
    result = ""
    for line in filter(None, map(str.strip, text.split("\n"))):
        spaceless = result and {script_of(result[-1]), script_of(line[0])} & set(SCRIPTS_WITHOUT_SPACES)
        result += line if not result or spaceless else f" {line}"
    return result


def heading(cue: dict) -> str:
    """Who speaks, to whom and how: "Kenji (m) → Aya (f) · worried"; "?" when it is not known. For other
    texts their kind."""
    parts = [cue["kind"]]
    if cue["kind"] == "dialogue":
        gender = f" ({cue['gender']})" if cue.get("gender") else ""
        listener = f" → {cue['to']}" if cue.get("to") else ""
        parts = [f"{cue.get('speaker', '?')}{gender}{listener}"]
    if cue.get("tone"):
        parts.append(cue["tone"])
    if cue.get("device"):
        parts.append("from a device")
    if cue["kind"] == "dialogue" and cue.get("position", BOTTOM) >= 7:
        parts.append("at the top")
    if cue.get("ad"):
        parts.append("advertisement")
    return " · ".join(parts)


def utterances(cues: list[dict]) -> Iterator[tuple[str, list[dict]]]:
    """Cues that belong together, because one person goes on speaking: (heading, cues)."""
    group: list[dict] = []
    for cue in cues:
        goes_on = (group and cue["kind"] not in PICTURE_KINDS and heading(cue) == heading(group[-1])
                   and cue["start"] - group[-1]["end"] < LONG_PAUSE)
        if group and not goes_on:
            yield heading(group[0]), group
            group = []
        group.append(cue)
    if group:
        yield heading(group[0]), group


def to_subtitles(cues: list[dict], texts: dict[int, str] | None = None) -> list[Subtitle]:
    """Subtitles with the numbers, times and places of the cues, and with other texts if they are given.

    Text from the picture that appears while somebody speaks goes to the top: at the bottom, where a plain
    subtitle file puts everything, it would mix with the dialogue."""
    spoken = [(cue["start"], cue["end"]) for cue in cues if cue["kind"] == "dialogue"]
    result = []
    for cue in cues:
        position = cue.get("position", BOTTOM)
        if position == BOTTOM and cue["kind"] in PICTURE_KINDS:
            if any(min(end, cue["end"]) - max(start, cue["start"]) > 0.1 for start, end in spoken):
                position = TOP
        text = texts[cue["n"]] if texts else cue["text"]
        result.append(Subtitle(cue["start"], cue["end"], text, position=position, number=cue["n"]))
    return result
