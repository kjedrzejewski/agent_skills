"""joining.py -- picture, sound and subtitles put together: one MKV with chapters and fonts.

  join(film, parts, sounds, subtitles, result, work)      write the finished file
  chapters(film)                                          (moment of the result, title) of every chapter

The result is always MKV, because joins bring their own settings of the decoder inside the stream. MKV allows
that. In MP4 it is against the rules, and some devices stumble over it.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from common.interleaving import contents_of, waiting
from common.media import probe, run, streams
from common.results import put_in_place, run_ffmpeg, unfinished_name
from common.system import Progress, write_file
from common.tracks import FONT_TYPES, chapter_text, track_code

from .film import Film, Track
from .packets import frames_in
from .parts import Part


# ---------------------------------------------------------------- chapters

def _own_chapters(film: Film) -> list[tuple[float, str]]:
    """Chapters of the sources. One that began before a piece starts with it, unless it only goes on after
    something was cut out of it."""
    found, last = [], None
    for piece in film.runs:
        inside: list[tuple[float, int, str]] = []
        for number, chapter in enumerate(probe(piece.source.path).get("chapters", []), 1):
            time = float(chapter["start_time"]) - piece.source.zero
            title = chapter.get("tags", {}).get("title") or f"Chapter {number}"
            if time <= piece.start:
                inside = [(piece.start, number, title)]
            elif time < piece.end:
                inside.append((time, number, title))
        for time, number, title in inside:
            if (piece.source.name, number) != last:
                found.append((piece.in_result(time), title))
            last = (piece.source.name, number)
    return found


def chapters(film: Film) -> list[tuple[float, str]]:
    """Chapters named in the list or, when it names none, those of the sources. A chapter begins with the
    first thing that belongs to it, sound or picture."""
    named = [(max(0.0, piece.in_result(min(piece.start, piece.sound_start))), piece.chapter)
             for piece in film.pieces if piece.chapter]
    return named or _own_chapters(film)


# ---------------------------------------------------------------- fonts

def _fonts(film: Film, work: Path) -> dict[str, Path]:
    """Fonts attached to the sources, as files by their names. Styled subtitles need them to look right."""
    found: dict[str, Path] = {}
    for source in film.sources.values():
        for stream in streams(source.path, "attachment"):
            name = Path(stream.get("tags", {}).get("filename", "")).name
            kind = Path(name).suffix.lower()
            if kind in FONT_TYPES and name not in found:
                found[name] = work / f"font_{len(found) + 1}{kind}"
                run(["ffmpeg", "-v", "error", "-nostdin", "-y", f"-dump_attachment:{stream['index']}",
                     found[name], "-i", source.path, "-map", f"0:{source.video.index}", "-t", "0",
                     "-f", "null", "-"])
    return found


# ---------------------------------------------------------------- joining

def _picture_list(film: Film, parts: list[Part], work: Path) -> Path:
    """The list of parts for ffmpeg. Names in it are relative, so the folder may have any name."""
    lines = ["ffconcat version 1.0"]
    for part in parts:
        lines += [f"file {part.file.name}", f"duration {float(part.count / film.fps):.6f}"]
    return write_file(work / "picture.ffconcat", "\n".join([*lines, ""]))


def _new_time_stamps(film: Film, parts: list[Part]) -> str:
    """A filter that puts every frame exactly on the grid and gives it a decoding time.

    Parts come from different encoders, which let different numbers of pictures wait for each other, so their
    own decoding times do not fit together. Counting packets does. The count is moved back until no picture
    would have to be shown before it is decoded, because then ffmpeg would change its display time."""
    order = np.concatenate([part.position + (part.order if part.copied else frames_in(part.file, film.fps))
                            for part in parts])
    lead = int((np.arange(len(order)) - order).max()) + 1
    frame = f"({film.fps.denominator}/{film.fps.numerator})"
    return f"setts=pts='round(round(PTS*TB/{frame})*{frame}/TB)':dts='round((N-{lead})*{frame}/TB)'"


def _track_arguments(kind: str, tracks: list[Track], first_input: int, result: Path) -> list:
    """Place, title, language and marks of all tracks of one kind ("a" or "s"). Each is a separate input."""
    arguments = []
    for number, track in enumerate(tracks):
        stream = f"{kind}:{number}"
        marks = "+".join((*(["default"] if track.default else []), *track.marks)) or "0"
        arguments += ["-map", f"{first_input + number}:0",
                      f"-metadata:s:{stream}", f"title={track.title}",
                      f"-metadata:s:{stream}", f"language={track_code(track.language, result) or 'und'}",
                      f"-disposition:{stream}", marks]
    return arguments


def join(film: Film, parts: list[Part], sounds: list[Path], subtitles: list[tuple[Track, Path]], result: Path,
         work: Path) -> None:
    """Put all tracks into one file. The picture is not touched, only its time stamps are new."""
    print(f"joining: {len(parts)} parts of the picture, {len(sounds) + len(subtitles)} other tracks")
    chapter_file = write_file(work / "chapters.txt", chapter_text(chapters(film), film.seconds))
    inputs = ["-f", "concat", "-safe", 0, "-i", _picture_list(film, parts, work)]
    for file in [*sounds, *(file for _, file in subtitles), chapter_file]:
        inputs += ["-i", file]
    first_subtitles = 1 + len(sounds)
    arguments = ["-map", "0:v:0", *_track_arguments("a", film.audio, 1, result),
                 *_track_arguments("s", [track for track, _ in subtitles], first_subtitles, result)]
    # The metadata come from the chapter file as well: with "none" the titles of the chapters would be lost
    chapters_from = first_subtitles + len(subtitles)
    arguments += ["-map_metadata", chapters_from, "-map_chapters", chapters_from,
                  "-metadata", f"title={film.title}"]

    styled = any(file.suffix == ".ass" for _, file in subtitles)
    for number, (name, font) in enumerate(_fonts(film, work).items() if styled else ()):
        arguments += ["-attach", font, f"-metadata:s:t:{number}", f"filename={name}",
                      f"-metadata:s:t:{number}", f"mimetype={FONT_TYPES[font.suffix]}"]
    size = sum(file.stat().st_size for file in [*(part.file for part in parts), *sounds])
    longest = max((contents_of(file).longest for _, file in subtitles), default=0.0)
    arguments += waiting(longest, size, film.seconds)
    unfinished = unfinished_name(result)
    try:
        run_ffmpeg([*inputs, *arguments, "-c", "copy", "-bsf:v", _new_time_stamps(film, parts),
                    "-default_mode", "passthrough", unfinished], Progress("  joining", film.count))
        put_in_place(unfinished, result)
    finally:
        unfinished.unlink(missing_ok=True)
