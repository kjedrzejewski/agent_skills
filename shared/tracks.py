"""tracks.py -- tracks inside files: finding one by its name, taking subtitles out, describing new ones.

  find_stream(path, stream, kind)   what ffprobe says about a stream such as "0:a:1" or "0:3"
  as_file(path, stream, folder)     a subtitle track of a film as a file of its own
  is_unicode(path)                  whether a text file is in UTF-8 or UTF-16
  marks_of(stream)                  what a stream is marked as, such as "forced" or "hearing_impaired"
  language_code("German")           "de"; language_of(stream) gives the code of what a file says
  track_code(language, result)      the language of a track as the container wants it
  chapter_text(marks, end)          chapters in the form ffmpeg reads
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .languages import find_language
from .media import run, streams
from .system import fail, write_file

TEXT_FILES = (".srt", ".ass", ".ssa", ".vtt")
BITMAP_SUBTITLES = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}      # pictures, not text
FONT_TYPES = {".ttf": "font/ttf", ".otf": "font/otf", ".ttc": "font/collection"}      # MKV can carry them


def find_stream(path: Path, stream: str, kind: str) -> dict:
    """A stream by its place among those of its kind ("0:a:1") or in the whole file ("0:3"). A wrong name is
    answered with a list of the right ones."""
    found = streams(path, kind)
    number = int(stream.rsplit(":", 1)[1])
    if stream.count(":") == 1:
        matching = [one for one in found if one["index"] == number]
    else:
        matching = found[number:number + 1] if stream[2] == kind[0] else []
    if not matching:
        fail(f"{path.name} has no {kind} track {stream}; it has: "
             + (", ".join(f"0:{kind[0]}:{place}" for place in range(len(found))) or "none"), 2)
    return matching[0]


def as_file(path: Path, stream: str, folder: Path) -> Path:
    """Styled subtitles are taken out as ASS, all others as SRT. The name of the file depends on the film and
    the track, so a track that is already there is not taken out again."""
    if path.suffix.lower() in TEXT_FILES:
        return path
    kind = "ass" if find_stream(path, stream, "subtitle")["codec_name"] in ("ass", "ssa") else "srt"
    film = path.stat()
    digest = hashlib.sha1(f"{path.name} {film.st_size} {film.st_mtime_ns} {stream}".encode()).hexdigest()[:12]
    target = folder / f"track_{digest}.{kind}"
    if not target.exists():
        write_file(target, run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-map", stream, "-c:s",
                                "copy" if kind == "ass" else "srt", "-f", kind, "-"]).stdout)
    return target


def is_unicode(path: Path) -> bool:
    """An old file in another encoding would be read as nonsense, so it is better to ask."""
    raw = path.read_bytes()
    try:
        raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8")
    except UnicodeDecodeError:
        return False
    return True


def marks_of(stream: dict) -> tuple[str, ...]:
    """Marks for special uses of a track ("forced", "comment", "hearing_impaired"…). Whether it is the default
    one is not among them, because that depends on the other tracks of the result."""
    return tuple(name for name, is_set in stream["disposition"].items() if is_set and name != "default")


# ---------------------------------------------------------------- languages and chapters

def language_code(text: str) -> str:
    """"German", "ger" or "de" -> "de". A language that is not in the table needs the three-letter code of the
    standard, because that is what MKV and MP4 store."""
    known = find_language(text)
    if not known and not re.fullmatch(r"[a-z]{3}", text):
        fail(f"Unknown language \"{text}\". Give its three-letter code (ISO 639-2), e.g. kat for Georgian", 2)
    return known.code if known else text


def language_of(stream: dict) -> str:
    """Code of the language that a file gives for one of its streams, or an empty text."""
    tag = stream.get("tags", {}).get("language", "und")
    known = find_language(tag)
    return known.code if known else tag.replace("und", "")


def track_code(code: str, result: Path) -> str:
    """The language code in the variant that the container expects; an unknown one stays as it is."""
    known = find_language(code) if code else None
    return known.track_code(result) if known else code


def chapter_text(marks: list[tuple[float, str]], end: float) -> str:
    """Content of a metadata file for ffmpeg. A chapter lasts until the next one or the end of the film."""
    lines, ends = [";FFMETADATA1"], [time for time, _ in marks[1:]] + [end]
    for (start, title), finish in zip(marks, ends):
        safe = re.sub(r"([=;#\\\n])", r"\\\1", title)
        lines += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={start * 1000:.0f}", f"END={finish * 1000:.0f}",
                  f"title={safe}"]
    return "\n".join([*lines, ""])
