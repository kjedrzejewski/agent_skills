"""subtitle_tracks.py -- subtitles moved to their new times, and labels shown on the picture.

  make_subtitles(film, work)      (track, file) for every subtitle track that has something to show

A track is written as SRT when all its sources have plain text, otherwise as ASS; labels need ASS too, because
only there text has a place on the picture.
"""
from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

from common.media import parse_time
from common.subtitles import ass_time, read_subtitles, write_srt
from common.tracks import as_file

from .film import Film, Label, Piece, Track
from .look import shown_size
from .styled import (LABEL, OWN_STYLES, Styled, join_styles, own_style, read_styled, resize, visible_braces,
                     write_styled)

SHORTEST = 0.2                  # seconds; if a cut leaves less of a subtitle, it would only flash
SMALL_LINE = 60                 # per cent; size of the lines of a label around its title


# ---------------------------------------------------------------- new times

def _new_times(film: Film, run: Piece, start: float, end: float) -> tuple[float, float] | None:
    """When a subtitle of a source is seen in the result; None when nothing worth showing is left of it.

    Speech may be heard before the picture of its piece and after it, so subtitles follow the sound too."""
    first = max(start, min(run.start, run.sound_start))
    last = min(end, max(run.end, run.sound_end))
    is_cut = last - first < end - start - 1e-6
    if last <= first or (is_cut and last - first < SHORTEST):
        return None
    begin, finish = max(0.0, run.in_result(first)), min(film.seconds, run.in_result(last))
    return (begin, finish) if finish > begin else None


def _hundredths(time: float) -> str:
    """ASS counts hundredths of a second. They are rounded down: a subtitle rounded up would still be there in
    the first frame after a cut."""
    return ass_time(math.floor(time * 100 + 0.01) / 100)


# ---------------------------------------------------------------- labels

def _label_event(label: Label, lines: list[str]) -> dict[str, str]:
    """The second line of a label is its title, the others are smaller; a single line is a title."""
    title = min(1, len(lines) - 1)
    shown = []
    for number, line in enumerate(lines):
        size = 100 if number == title else SMALL_LINE
        shown.append(f"{{\\fscx{size}\\fscy{size}}}{visible_braces(line)}")
    return {"Layer": "10", "Start": _hundredths(label.start), "End": _hundredths(label.end), "Style": LABEL,
            "Text": r"{\fad(400,500)}" + r"\N".join(shown)}        # comes and goes softly (milliseconds)


# ---------------------------------------------------------------- the tracks

def _write_ass(film: Film, track: Track, files: dict[str, Path], labels: list[dict], target: Path) -> None:
    across, down = shown_size(film.pieces[0].source)
    width, height = round(1080 * across / down), 1080   # layout of texts that have none of their own
    documents = {name: read_styled(path, width, height) for name, path in files.items()}
    first = next((document for document in documents.values() if document.styles), Styled(width, height))
    for document in documents.values():
        resize(document, first.width, first.height)
    styles, events = join_styles(documents), list(labels)
    for run in film.runs:
        document = documents.get(run.source.name)
        for event in document.events if document else []:
            times = _new_times(film, run, parse_time(event["Start"]), parse_time(event["End"]))
            if times:
                events.append({**event, "Start": _hundredths(times[0]), "End": _hundredths(times[1])})
    for name in OWN_STYLES:
        if any(event["Style"] == name for event in events):
            styles[name] = own_style(name, track.language, first.height)
    info = {"ScriptType": "v4.00+", "WrapStyle": "0", "ScaledBorderAndShadow": "yes", **first.info,
            "PlayResX": f"{first.width:.0f}", "PlayResY": f"{first.height:.0f}",
            "Title": track.title or film.title}
    write_styled(target, info, styles, events)


def _write_srt(film: Film, files: dict[str, Path], target: Path) -> None:
    found = []
    subtitles = {name: read_subtitles(path, may_be_empty=True) for name, path in files.items()}
    for run in film.runs:
        for subtitle in subtitles.get(run.source.name, []):
            times = _new_times(film, run, subtitle.start, subtitle.end)
            if times:
                found.append(replace(subtitle, start=times[0], end=times[1]))
    write_srt(target, sorted(found, key=lambda subtitle: subtitle.start))


def make_subtitles(film: Film, work: Path) -> list[tuple[Track, Path]]:
    """Write the files of all subtitle tracks. A track with nothing to show in the result is left out."""
    result = []
    for number, track in enumerate(film.subtitles, 1):
        files = {name: as_file(path, stream, work) for name, (path, stream) in track.inputs.items()}
        labels = [_label_event(label, label.lines(track.language)) for label in film.labels
                  if label.lines(track.language)]
        if labels or any(path.suffix.lower() == ".ass" for path in files.values()):
            target = work / f"subtitles_{number}.ass"
            _write_ass(film, track, files, labels, target)
        else:
            target = work / f"subtitles_{number}.srt"
            _write_srt(film, files, target)
        count = len(read_subtitles(target, may_be_empty=True))
        name = f"subtitles {number}/{len(film.subtitles)}: {track.title or track.language or 'track'}"
        if count:
            print(f"{name}: {count}" + (f", among them {len(labels)} labels" if labels else ""))
            result.append((track, target))
        else:
            print(f"{name}: nothing to show in the chosen pieces, left out")
    return result
