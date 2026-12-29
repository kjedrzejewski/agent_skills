"""cut_list.py -- the cut list: from the JSON file to a Film, with mistakes reported in plain words.

  read_list(file)              the list as written, after a check of its structure
  build_film(data, folder)     sources opened, pieces counted in whole frames, tracks found, labels placed

A piece consists of whole frames, so its times are rounded to the nearest one; the frame at "end" is the
first one left out. What the fields mean is described in the header of edit_video.py.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

from common.media import clock, parse_time, streams
from common.system import fail
from common.tracks import (BITMAP_SUBTITLES, TEXT_FILES, find_stream, is_unicode, language_code, language_of,
                           marks_of)

from .film import Film, Label, Piece, Source, Track

# "note" is for the author of the list; notes of pieces are shown in the plan
FIELDS = {
    "list": {"title", "sources", "pieces", "audio", "subtitles", "labels", "note"},
    "piece": {"source", "start", "end", "black", "fade_in", "fade_out", "picture_fade_in", "picture_fade_out",
              "sound_start", "sound_end", "chapter", "note"},
    "track": {"title", "language", "default", "tracks", "note"},
    "label": {"piece", "after", "duration", "text", "note"},
}
STREAM = re.compile(r"0:(?:[a-z]:)?\d+")        # "0:a:1" or "0:3"; anything else is the name of a file
ROUNDING = 0.002                                # seconds; a smaller correction is not worth a message
LABEL_SECONDS = 7.0                             # enough to read a title without hurry


# ---------------------------------------------------------------- reading the file

def _check_fields(entry: dict, kind: str, where: str) -> None:
    """A misspelt field would be ignored silently, so it is reported."""
    if not isinstance(entry, dict):
        fail(f"{where}: expected an object in braces, found {json.dumps(entry)}", 2)
    for name in entry:
        if name not in FIELDS[kind]:
            fail(f"{where}: unknown field \"{name}\". Known fields: {', '.join(sorted(FIELDS[kind]))}", 2)


def _check_files(entry: dict, where: str) -> None:
    if not isinstance(entry, dict) or not all(isinstance(value, str) for value in entry.values()):
        fail(f"{where}: expected something like {{\"a\": \"part1.mkv\"}}, found {json.dumps(entry)}", 2)


def read_list(file: Path) -> dict:
    if not file.is_file():
        fail(f"No such file: {file}", 2)
    try:
        data = json.loads(file.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as error:
        fail(f"{file.name}, line {error.lineno}, column {error.colno}: {error.msg}", 2)
    _check_fields(data, "list", file.name)
    for name in ("sources", "pieces"):
        if not data.get(name):
            fail(f"{file.name}: \"{name}\" is missing or empty", 2)
    _check_files(data["sources"], "sources")
    for name, kind in (("pieces", "piece"), ("audio", "track"), ("subtitles", "track"), ("labels", "label")):
        for number, entry in enumerate(data.get(name) or []):
            _check_fields(entry, kind, f"{name}[{number}]")
            if kind == "track":
                _check_files(entry.get("tracks") or {}, f"{name}[{number}], tracks")
    return data


# ---------------------------------------------------------------- pieces

def _file(folder: Path, name: str) -> Path:
    path = folder / Path(name).expanduser()
    if not path.is_file():
        fail(f"No such file: {path}", 2)
    return path


def _seconds(entry: dict, name: str) -> float:
    value = parse_time(entry.get(name) or 0)
    if value < 0:
        fail(f"\"{name}\" cannot be negative: {entry[name]}", 2)
    return value


def _on_a_frame(source: Source, time: float, what: str) -> float:
    """The time of the nearest frame. A visible change of the wanted time is reported."""
    exact = source.time(max(0, source.frame(time)))
    if abs(exact - time) > ROUNDING and time > source.first_frame:
        print(f"{what}: {clock(time, 3)} lies between frames, used {clock(exact, 3)}")
    return exact


def _range(entry: dict, source: Source, fps: Fraction, what: str) -> tuple[float, int]:
    """Start of a piece in the source and its length in frames of the result."""
    start = _on_a_frame(source, _seconds(entry, "start"), f"{what}, start")
    end = source.end
    if entry.get("end") not in (None, "end"):
        wanted = _on_a_frame(source, _seconds(entry, "end"), f"{what}, end")
        if wanted > end + ROUNDING:
            print(f"{what}, end: {clock(wanted, 3)} is after the end of {source.path.name}, "
                  f"used {clock(end, 3)}")
        end = min(end, wanted)
    count = round((end - start) * float(fps))
    if count < 1:
        fail(f"{what}: nothing between {clock(start, 3)} and {clock(end, 3)} in {source.path.name}", 2)
    return start, count


def _piece(number: int, entry: dict, sources: dict[str, Source], fps: Fraction) -> Piece:
    what = f"piece {number}"
    source = sources.get(entry.get("source"))
    if not source:
        fail(f"{what}: \"source\" must be one of: {', '.join(sources)}", 2)
    start, count = _range(entry, source, fps, what)
    piece = Piece(number, source, start, count, fps, chapter=str(entry.get("chapter") or ""),
                  note=str(entry.get("note") or ""))
    for name in ("black", "picture_fade_in", "picture_fade_out"):
        setattr(piece, name, round(_seconds(entry, name) * float(fps)))
    for name in ("fade_in", "fade_out"):
        if entry.get(name) is not None:
            setattr(piece, name, _seconds(entry, name))
    piece.sound_start = piece.start if entry.get("sound_start") is None else _seconds(entry, "sound_start")
    piece.sound_end = piece.end if entry.get("sound_end") is None else _seconds(entry, "sound_end")
    if piece.sound_end <= piece.sound_start:
        fail(f"{what}: the sound ends before it starts", 2)
    if piece.picture_fade_in + piece.picture_fade_out > piece.count:
        fail(f"{what}: the fades of the picture are longer than the piece", 2)
    return piece


def _pieces(entries: list[dict], sources: dict[str, Source]) -> list[Piece]:
    """All pieces one after another. The first one sets the frame rate of the result."""
    first = sources.get(entries[0].get("source"))
    fps = first.fps if first else Fraction(25)          # without a source the first piece stops the program
    pieces, position = [], 0
    for number, entry in enumerate(entries):
        piece = _piece(number, entry, sources, fps)
        piece.position = position + piece.black
        position = piece.position + piece.count
        pieces.append(piece)
    return pieces


# ---------------------------------------------------------------- tracks

def _origin(name: str, kind: str, source: Source, folder: Path) -> tuple[Path, str, tuple[str, ...]]:
    """Where a listed track comes from: file, stream, marks. `name` is a stream of the source or a file."""
    if STREAM.fullmatch(name):
        path, stream = source.path, name
    else:
        path, stream = _file(folder, name), f"0:{kind[0]}:0"
    if path.suffix.lower() in TEXT_FILES:
        if not is_unicode(path):
            fail(f"{path.name} is not in UTF-8. Save it in UTF-8 first, in any text editor.", 2)
        return path, stream, ()
    found = find_stream(path, stream, kind)
    if found.get("codec_name") in BITMAP_SUBTITLES:
        fail(f"{path.name}, track {stream}: subtitles that are pictures, not text, cannot be cut", 2)
    return path, stream, marks_of(found)


def _listed_tracks(entries: list[dict], kind: str, sources: dict[str, Source], folder: Path) -> list[Track]:
    """Tracks named in the list: for every source one of its own streams or a separate file."""
    tracks = []
    for entry in entries:
        language = language_code(str(entry["language"])) if entry.get("language") else ""
        track = Track(str(entry.get("title") or ""), language, default=bool(entry.get("default")))
        for name, value in (entry.get("tracks") or {}).items():
            if name not in sources:
                fail(f"Track \"{track.title}\": unknown source \"{name}\"", 2)
            path, stream, marks = _origin(value, kind, sources[name], folder)
            track.inputs[name] = (path, stream)
            track.marks = track.marks or marks
        if kind == "audio" and not track.inputs:
            fail(f"Sound track \"{track.title}\" names no \"tracks\"", 2)
        tracks.append(track)
    return tracks


def _keys(source: Source, kind: str, by_language: bool) -> dict:
    """A key that means the same in every source -> number of the track. The key is (language, how many tracks
    of this language came before) or, when languages are not known, just the place."""
    found: dict = {}
    languages: list[str] = []
    for number, stream in enumerate(streams(source.path, kind)):
        if stream.get("codec_name") in BITMAP_SUBTITLES:
            print(f"left out: subtitles 0:s:{number} of {source.path.name} are pictures, not text")
            continue
        language = language_of(stream)
        found[(language, languages.count(language)) if by_language else len(found)] = number
        languages.append(language)
    return found


def _common_tracks(kind: str, sources: list[Source]) -> list[Track]:
    """Tracks that every source has, matched by language when all files name it. When every film has just one
    sound track, they belong together whatever language is written there."""
    of_all = [streams(source.path, kind) for source in sources]
    languages_known = all(language_of(stream) for found in of_all for stream in found)
    single_sound = kind == "audio" and max(map(len, of_all)) == 1
    keys = {source.name: _keys(source, kind, languages_known and not single_sound) for source in sources}
    common = [key for key in keys[sources[0].name] if all(key in found for found in keys.values())]
    for source in sources:
        for key, number in keys[source.name].items():
            if key not in common:
                print(f"left out: {kind} track 0:{kind[0]}:{number} of {source.path.name}, because not every "
                      f"source has one like it (a list can name tracks one by one)")
    tracks = []
    for key in common:
        stream = of_all[0][keys[sources[0].name][key]]
        inputs = {source.name: (source.path, f"0:{kind[0]}:{keys[source.name][key]}") for source in sources}
        tracks.append(Track(stream.get("tags", {}).get("title", ""), language_of(stream),
                            bool(stream["disposition"]["default"]), inputs, marks_of(stream)))
    return tracks


def _with_one_default(tracks: list[Track], needed: bool) -> list[Track]:
    """At most one track is switched on; when one is `needed`, exactly one."""
    marked = [track for track in tracks if track.default] or (tracks if needed else [])
    chosen = marked[0] if marked else None
    return [replace(track, default=track is chosen) for track in tracks]


# ---------------------------------------------------------------- labels and the whole film

def _label(entry: dict, pieces: list[Piece]) -> Label:
    number, text = entry.get("piece"), entry.get("text")
    if not isinstance(number, int) or not 0 <= number < len(pieces):
        fail(f"A label needs \"piece\", a number from 0 to {len(pieces) - 1}", 2)
    if not text:
        fail(f"The label of piece {number} has no \"text\"", 2)
    lines = {name if name == "*" else language_code(name): [value] if isinstance(value, str) else list(value)
             for name, value in (text if isinstance(text, dict) else {"*": text}).items()}
    start = pieces[number].in_result(pieces[number].start) + _seconds(entry, "after")
    end_of_film = pieces[-1].in_result(pieces[-1].end)
    if start >= end_of_film:
        fail(f"The label of piece {number} would begin after the end of the film", 2)
    return Label(start, min(start + (_seconds(entry, "duration") or LABEL_SECONDS), end_of_film), lines)


def build_film(data: dict, folder: Path) -> Film:
    """The Film that a list describes; `folder` is where its relative paths start."""
    sources = {name: Source(name, _file(folder, path)) for name, path in data["sources"].items()}
    pieces = _pieces(data["pieces"], sources)
    used = {name: source for name, source in sources.items()
            if any(piece.source is source for piece in pieces)}
    tracks = {}
    for name, kind in (("audio", "audio"), ("subtitles", "subtitle")):
        listed = data.get(name)
        found = (_common_tracks(kind, list(used.values())) if listed is None
                 else _listed_tracks(listed, kind, sources, folder))
        tracks[name] = _with_one_default(found, needed=kind == "audio")
    labels = [_label(entry, pieces) for entry in data.get("labels") or []]
    if labels and not tracks["subtitles"]:              # labels need a track to be shown in
        languages = sorted({language for label in labels for language in label.text} - {"*"}) or [""]
        tracks["subtitles"] = [Track("", language, language == languages[0]) for language in languages]
    return Film(str(data.get("title") or ""), used, pieces, tracks["audio"], tracks["subtitles"], labels)
