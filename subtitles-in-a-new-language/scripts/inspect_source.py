#!/usr/bin/env python3
"""inspect_source.py -- what a film offers for making subtitles, and which commands come next.

Usage:
  inspect_source.py movie.mkv                        everything
  inspect_source.py movie.mkv --lang ja              the language of the film is known
  inspect_source.py movie.mkv old/movie.en.ass       also look at a file that lies somewhere else
  inspect_source.py movie.mkv --no-picture           tracks and files only, without looking at the picture
  inspect_source.py movie.mkv -o inspection.json     also save it as data for other programs

Output: picture, sound, subtitle tracks and files next to the film (number of subtitles, language, an
example), chapters, black bars, zones where text keeps appearing in the picture with a ready --region, and at
the end a suggested route: commands that can be copied.

How it works: up to 120 pictures from all over the film are read. Rows of the picture on which many different
texts appear are a zone of subtitles; a text that is always the same is a watermark. Zones are a proposal:
before a long run try the command on a minute or two (--start, --end) and compare the result with the film.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from common.languages import Language, find_language, language, language_of_file
from common.media import Video, clock, duration, probe, run, streams, video_info
from common.subtitles import Subtitle, plain_text, read_subtitles
from common.system import command_line, fail, rerun_with, setup_console, write_file

SCRIPTS = Path(__file__).resolve().parent
PICTURES = 120              # looked at in a long film; enough to notice a song that is heard for a minute
PICTURES_SLOW = 60          # for readers that need seconds for a whole picture
WIDTH = 1920                # px; pictures are reduced to this width before they are read
GAP = 0.057                 # part of the width; a wider gap in a line separates two texts
LARGE_FILE = 8e9            # bytes; counting subtitles means reading the whole file, which then takes long
LONG_FILM = 600.0           # s; worth a trial on a short stretch first

BITMAP = ("hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub")
SHOW_AND_CLEAR = ("hdmv_pgs_subtitle", "dvb_subtitle")      # two packets for every subtitle
SUBTITLE_FILES = (".srt", ".ass", ".ssa", ".vtt")
BITMAP_FILES = (".sup", ".idx", ".sub")
SOUND_FILES = (".mka", ".m4a", ".mp3", ".ac3", ".eac3", ".dts", ".flac", ".wav", ".opus", ".aac")
VIDEO_FILES = (".mkv", ".mp4", ".m4v", ".mov", ".avi", ".webm", ".ts", ".m2ts", ".wmv", ".mpg")

ZONE_NAMES = {"dialogue": "Dialogue",
              "top": "Upper line (a second speaker, a radio)",
              "side": "Text at the side (a song, captions)",
              "middle": "Text in the middle (titles, cards), not subtitles",
              "watermark": "Always the same (a watermark)"}
SUBTITLE_ZONES = ("dialogue", "top", "side")


@dataclass
class Source:
    """Subtitles or sound: a track of the film or a file next to it."""
    where: str                              # "0:s:1" or a file name
    kind: str                               # "text", "bitmap", "sound", "transcript"
    codec: str = ""
    language: str = ""                      # code, or empty when unknown
    language_is_guess: bool = False
    title: str = ""
    default: bool = False
    count: int | None = None                # number of subtitles
    example: str = ""
    last: float | None = None               # end of the last subtitle in seconds


@dataclass
class TextZone:
    """A place in the picture where text keeps appearing."""
    kind: str                               # a key of ZONE_NAMES
    region: tuple[int, int, int, int]       # x, y, width, height in pixels
    on_black: bool
    share: float                            # part of the pictures with text there
    examples: list[str] = field(default_factory=list)

    @property
    def option(self) -> str:
        """The region as the tools want it: "0:940:1920:140"."""
        return ":".join(map(str, self.region))


@dataclass
class Look:
    """What the pictures taken all over the film showed."""
    bars: dict[str, int]                    # thickness of the black bars in pixels
    zones: list[TextZone] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)          # different texts, for guessing the language
    reader: str = ""                        # empty when no text reader here knows the languages


def attempt(action: Callable, *arguments: object):
    """What a shared function returns, or None where it would end the program with a message."""
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            return action(*arguments)
        except SystemExit:
            return None


# ---------------------------------------------------------------- tracks

def track_sources(video: Path, kind: str) -> list[Source]:
    """The "audio" or "subtitle" tracks of the film."""
    found = []
    for index, stream in enumerate(streams(video, kind)):
        tags = {key.lower(): value for key, value in stream.get("tags", {}).items()}
        codec = stream.get("codec_name", "?")
        known = find_language(tags.get("language", ""))
        found.append(Source(where=f"0:{kind[0]}:{index}", codec=codec,
                            kind="sound" if kind == "audio" else "bitmap" if codec in BITMAP else "text",
                            language=known.code if known else "", title=tags.get("title", ""),
                            default=bool(stream.get("disposition", {}).get("default"))))
    return found


def look_into_subtitle_tracks(video: Path, tracks: list[Source]) -> None:
    """Count the subtitles of every track and take an example; this reads the whole file."""
    if tracks and video.stat().st_size > LARGE_FILE:
        print("Counting the subtitles in a large file takes a while…", flush=True)
    text = [track for track in tracks if track.kind == "text"]
    if text:
        with tempfile.TemporaryDirectory() as folder:
            files = [Path(folder) / f"{number}.srt" for number in range(len(text))]
            outputs: list = []
            for track, file in zip(text, files):
                outputs += ["-map", track.where, "-c:s", "srt", file]
            run(["ffmpeg", "-v", "error", "-nostdin", "-i", video, *outputs], check=False)
            for track, file in zip(text, files):
                describe(track, attempt(read_subtitles, file))
    if len(text) < len(tracks):
        count_bitmaps(video, tracks)


def count_bitmaps(video: Path, tracks: list[Source]) -> None:
    listing = run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "s",
                   "-show_entries", "stream=nb_read_packets", "-of", "json", video]).stdout
    for track, stream in zip(tracks, json.loads(listing)["streams"]):
        if track.kind == "bitmap":
            track.count = int(stream.get("nb_read_packets", 0)) // (2 if track.codec in SHOW_AND_CLEAR else 1)


def describe(source: Source, subtitles: list[Subtitle] | None) -> None:
    """Fill in number and example, and the language if the track or the file name did not tell it."""
    if not subtitles:
        return
    texts = [plain_text(subtitle.text) for subtitle in subtitles]
    source.count, source.last = len(subtitles), max(subtitle.end for subtitle in subtitles)
    source.example = max(texts[len(texts) // 3:][:5], key=len).replace("\n", " / ")
    if not source.language:
        from picture_text.guess import guess_language
        guess = guess_language(texts[:200])
        source.language, source.language_is_guess = (guess.code, True) if guess else ("", False)


# ---------------------------------------------------------------- files next to the film

def files_beside(video: Path) -> list[Path]:
    """Files that seem to belong to the film: with the same beginning of the name, or all of them if it is the
    only film in the folder."""
    others = [file for file in sorted(video.absolute().parent.iterdir())
              if file.is_file() and file.name != video.name and not file.name.startswith(".")]
    only_film = not any(file.suffix.lower() in VIDEO_FILES for file in others)
    alone_useful = SUBTITLE_FILES + BITMAP_FILES + SOUND_FILES
    return [video.with_name(file.name) for file in others
            if (file.suffix.lower() in alone_useful and only_film)
            or (file.suffix.lower() in (*alone_useful, ".json") and file.name.startswith(video.stem))]


def file_source(file: Path) -> Source | None:
    """What a file is; None for a JSON file that is not a transcript."""
    suffix = file.suffix.lower()
    at_end = re.search(r"[-_ \[(]([a-z]{2,3}(-[a-z]{2,4})?)[\])]?$", file.stem, re.I)   # movie [pt-BR].srt
    known = language_of_file(file) or (find_language(at_end[1]) if at_end else None)
    source = Source(str(file), "text", suffix[1:], known.code if known else "")
    if suffix == ".json":
        try:
            segments = json.loads(file.read_text(encoding="utf-8"))["segments"]
        except (ValueError, KeyError, TypeError):
            return None
        source.kind, source.count = "transcript", len(segments)
    elif suffix in SUBTITLE_FILES:
        describe(source, attempt(read_subtitles, file))
    else:
        source.kind = "bitmap" if suffix in BITMAP_FILES else "sound"
    return source


# ---------------------------------------------------------------- the picture

def look_at_picture(video: Path, info: Video, languages: list[Language]) -> Look:
    """Take pictures all over the film, measure the black bars, read the texts and find their zones."""
    from ocr import available, reader
    from picture_text.lines import Line, lines_of
    from picture_text.sampling import pictures_from
    from picture_text.zones import CROWDED, black_bars, find_zones
    print("Looking at the picture…", flush=True)
    engines = available(languages)
    most = PICTURES if engines[:1] == ["vision"] else PICTURES_SLOW
    scale = min(1.0, WIDTH / info.width)
    size = (round(info.width * scale), round(info.height * scale))
    pictures = pictures_from(video, min(most, max(10, int(2 * info.duration))), size=size)
    thickness = (round(bar / scale) for bar in black_bars(pictures))
    bars = dict(zip(("top", "bottom", "left", "right"), thickness))
    if not engines:
        return Look(bars)
    with reader(languages, engines[0]) as ocr:
        seen = [[Line(line.text, line.confidence, _in_percent(line.box, size))
                 for line in lines_of(readings, GAP * size[0]) if ocr.is_sure(line.confidence)]
                for readings in ocr.read(pictures)]
    zones = [TextZone(zone.kind, region_for(zone, info, bars), in_bar(zone.box, info, bars),
                      round(zone.share, 2), zone.texts[:40]) for zone in find_zones(seen)]
    watermarks = {text for zone in zones if zone.kind == "watermark" for text in zone.examples}
    texts = {line.text for lines in seen if len(lines) <= CROWDED for line in lines} - watermarks
    return Look(bars, merge_zones(zones), sorted(texts), engines[0])


def _in_percent(box: tuple, size: tuple[int, int]) -> tuple:
    return tuple(100 * value / whole for value, whole in zip(box, size * 2))


def in_bar(box: tuple, info: Video, bars: dict) -> bool:
    middle = (box[1] + box[3]) / 200 * info.height
    return middle < bars["top"] or middle > info.height - bars["bottom"]


def region_for(zone, info: Video, bars: dict) -> tuple[int, int, int, int]:
    """The region to read: a whole black bar, or the rows of the zone with room for longer lines."""
    left, top, right, bottom = zone.box
    if in_bar(zone.box, info, bars):
        if top < 50:
            return 0, 0, info.width, bars["top"]
        return 0, info.height - bars["bottom"], info.width, bars["bottom"]
    if zone.kind == "watermark":
        left, right = left - zone.line_height / 2, right + zone.line_height / 2
    elif zone.kind == "side":
        left, right = (left - 3, 100) if left > 50 else (0, right + 3)
    else:                                           # centred: the longest line may still be coming
        half = max(45.0, 53 - left, right - 47)
        left, right = 50 - half, 50 + half
    if zone.kind != "watermark" and bottom - top < 1.8 * zone.line_height:
        second_line = 1.4 * zone.line_height        # only single lines so far; two may come
        top, bottom = (top - second_line, bottom) if top > 50 else (top, bottom + second_line)
    room = 0.4 * zone.line_height
    left, right = max(0, left) * info.width / 100, min(100, right) * info.width / 100
    top, bottom = max(0, top - room) * info.height / 100, min(100, bottom + room) * info.height / 100
    return round(left), round(top), round(right) - round(left), round(bottom) - round(top)


def merge_zones(zones: list[TextZone]) -> list[TextZone]:
    """Zones of subtitles on the same rows (dialogue, and a song at the side) get one region around them;
    read_burned_subtitles.py tells the texts apart by the gap between them."""
    merged: list[TextZone] = []
    for zone in zones:
        x, y, width, height = zone.region
        for other in merged:
            x2, y2, width2, height2 = other.region
            shared = min(y + height, y2 + height2) - max(y, y2)
            if {zone.kind, other.kind} <= set(SUBTITLE_ZONES) and shared > 0.3 * min(height, height2):
                left, top = min(x, x2), min(y, y2)
                other.region = (left, top, max(x + width, x2 + width2) - left,
                                max(y + height, y2 + height2) - top)
                other.examples += zone.examples
                break
        else:
            merged.append(zone)
    return merged


def languages_of(given: list[Language], sound: list[Source], look: Look | None) -> tuple[str, list[str], str]:
    """(spoken language, languages of the text in the picture with the main one first, explanation).

    If nothing tells which language is spoken, it is taken to be that of the text."""
    from picture_text.guess import guess_languages
    if given:
        names = ", ".join(lang.name for lang in given)
        return given[0].code, [lang.code for lang in given], f"{names} (given)."
    with_language = sorted((track for track in sound if track.language), key=lambda track: not track.default)
    spoken = with_language[0].language if with_language else ""
    zones = look.zones if look else []
    in_zones = [text for zone in zones if zone.kind in SUBTITLE_ZONES for text in zone.examples]
    guesses = guess_languages(in_zones or (look.texts if look else []))
    # The main language of bilingual subtitles is the spoken one; if that is unknown, rather not English.
    written = [lang.code for lang in sorted(guesses, key=lambda g: (g.code != spoken, g.code == "en"))]
    notes = [f"spoken {language(spoken).name} (from the sound track)"] if spoken else []
    if written:
        names = " and ".join(language(code).name for code in written)
        notes.append(f"written {names} (guessed from the picture)")
    note = (f"{', '.join(notes)}. If that is wrong, run this again with --lang." if notes else
            "unknown. The commands depend on it, so run this again with --lang.")
    return spoken or "".join(written[:1]), written, note


# ---------------------------------------------------------------- the suggested route

class Route:
    """Numbered steps from the film to a verified source text, each with a command that can be copied."""

    def __init__(self, video: Path):
        self.video = video
        self.base = video.with_suffix("").name
        self.steps: list[dict] = []
        self.bases: list[str] = []              # subtitle files in the language of the film, best first
        self.hints: list[str] = []              # files in other languages: they help, but are never the base

    def add(self, why: str, script: str, *arguments: object) -> None:
        self.steps.append({"why": why, "command": command_line(SCRIPTS / script, *arguments)})

    def add_burned(self, zones: list[TextZone], languages: list[str], spoken: str) -> None:
        zones = [zone for zone in zones if zone.kind in SUBTITLE_ZONES]
        if not zones:
            return
        regions = [part for zone in zones for part in ("--region", zone.option)]
        name = f"{self.base}.{languages[0]}"
        bilingual = len({language(code).script for code in languages}) > 1      # one script cannot be split
        hint = " Try a minute first (--start 5:00 --end 6:00)." if duration(self.video) > LONG_FILM else ""
        role = ("exact times and the true spelling of names" if languages[0] == spoken else
                "in another language than the film, so only a check of meaning and times")
        self.add(f"Subtitles burned into the picture: {role}.{hint}",
                 "read_burned_subtitles.py", self.video,
                 *regions, "--lang", ",".join(languages), *(["--split-scripts"] if bilingual else []),
                 "-o", f"{name}.srt")
        (self.bases if languages[0] == spoken else self.hints).append(f"{name}.srt")
        self.hints += [f"{name}.other.srt"] if bilingual else []

    def add_text_track(self, track: Source, spoken: str) -> None:
        number = track.where.rsplit(":", 1)[-1]
        suffix = {"ass": "ass", "ssa": "ass", "webvtt": "vtt"}.get(track.codec, "srt")
        name = f"{self.base}.{track.language or f'track{number}'}.{suffix}"
        if name in self.bases + self.hints:
            name = f"{self.base}.track{number}.{suffix}"
        best = bool(track.language) and track.language == spoken
        self.add(f"Subtitles in the file{', in the language of the film: the best base' if best else ''}. "
                 "Measure their offset before building on them.", "subtitle_files.py", "extract", self.video,
                 "--track", track.where, "-o", name)
        if best:
            self.bases.insert(0, name)
        else:
            self.hints.append(name)

    def add_bitmap_track(self, track: Source, spoken: str) -> None:
        code = track.language or spoken or "en"
        drawn = f"{self.base}.track{track.where.rsplit(':', 1)[-1]}.mkv"
        name = f"{self.base}.{code}.srt"
        if name in self.bases + self.hints:
            name = str(Path(drawn).with_suffix(".srt"))
        self.add("Bitmap subtitles are pictures: first draw them on black …", "subtitle_files.py", "extract",
                 self.video, "--track", track.where, "--on-black", drawn)
        self.add("… then read them.", "read_burned_subtitles.py", drawn, "--region", "0:0:100%:100%",
                 "--mode", "bar", "--lang", code, "-o", name)
        (self.bases if code == spoken else self.hints).append(name)

    def add_joining(self, speech: str, spoken: str) -> None:
        """The last step: one base, and next to it everything else that says something about the text."""
        base = self.bases[0] if self.bases else speech
        sources = []
        for name in [speech, *self.bases[1:], *self.hints]:
            if name != base:
                label = "asr" if name == speech else Path(name).stem.rsplit(".", 1)[-1]
                sources += ["--source", f"{label}={name}"]
        self.add("Put the sources together.", "cues.py", "create", "-o", "cues.json", "--base", base,
                 "--lang", spoken or "en", "--video", self.video, *sources)


def suggest(video: Path, tracks: dict[str, list[Source]], zones: list[TextZone], spoken: str,
            written: list[str], can_read: bool) -> list[dict]:
    """The steps for this film: every source that is there, then joining them. `can_read` = there is a reader
    for text in the picture."""
    route = Route(video)
    if spoken:                                      # otherwise not even the picture told the language
        route.add_burned(zones, written or [spoken], spoken)
    for track in tracks["subtitles"]:
        if track.kind == "text":
            route.add_text_track(track, spoken)
        else:
            route.add_bitmap_track(track, spoken)
    speech = f"{route.base}.asr.srt"
    role = "finds lines without a subtitle" if route.bases else "here it is the only base"
    in_language = [track.where for track in tracks["sound"] if track.language == spoken]
    choice = ["--track", in_language[0]] if in_language and in_language[0] != "0:a:0" else []      # not a dub
    route.add(f"Speech: {role}.", "transcribe.py", video, *choice, "--lang", spoken or "auto", "-o", speech)
    skips = [part for zone in zones if zone.kind != "middle" for part in ("--skip", zone.option)]
    if can_read:
        route.add("Signs, captions and cards in the picture.", "read_screen_text.py", video,
                  "--lang", ",".join(written) or spoken or "en", *skips, "-o", f"{route.base}.screen")
    for file in tracks["files"]:
        if file.kind == "text":
            in_film_language = file.language and file.language == spoken
            (route.bases if in_film_language else route.hints).append(file.where)
    route.add_joining(speech, spoken)
    return route.steps


# ---------------------------------------------------------------- the report

def line_about(source: Source) -> str:
    lang = language(source.language).name if source.language else "language not given"
    parts = [source.where, source.kind if source.kind != "sound" else "", source.codec,
             lang + (" (guessed)" if source.language_is_guess else ""),
             f"{source.count} subtitles" if source.count is not None else "",
             f"until {clock(source.last)}" if source.last else "",
             f"\"{source.title}\"" if source.title else "", "default" if source.default else ""]
    return "  " + " · ".join(filter(None, parts)) + (f"\n      {source.example}" if source.example else "")


def print_report(report: dict, tracks: dict[str, list[Source]], look: Look | None) -> None:
    """The report for a person; -o saves the same as data."""
    picture = report["picture"]
    print(f"\n{report['video']}\n{clock(picture['duration'])}, {picture['width']}×{picture['height']}, "
          f"{picture['fps']:.3f} frames per second, {picture['codec']}")
    headings = {"sound": "Sound", "subtitles": "Subtitles in the file", "files": "Files next to the film"}
    for key, heading in headings.items():
        print(f"\n{heading}" + ("" if tracks[key] else ": none"))
        for source in tracks[key]:
            print(line_about(source))
    if report["chapters"]:
        print(f"\nChapters: {len(report['chapters'])}")
        for chapter in report["chapters"][:12]:
            print(f"  {clock(chapter['start'])}  {chapter['title']}")
    if look:
        print_look(look)
    print(f"\nLanguage: {report['language_note']}\n\nSuggested route")
    for number, step in enumerate(report["route"], 1):
        print(f"  {number}. {step['why']}\n     {step['command']}")


def print_look(look: Look) -> None:
    bars = [f"{side} {thickness} px" for side, thickness in look.bars.items() if thickness]
    print(f"\nBlack bars: {', '.join(bars) or 'none'}")
    if not look.reader:
        print("\nText in the picture: not read, because no suitable text reader is here.\n"
              "scripts/ocr.py --list shows why.")
    elif not look.zones:
        print("\nText in the picture: no zone of subtitles found")
    else:
        print(f"\nText in the picture (read by {look.reader})")
    for zone in look.zones:
        option = {"watermark": "--skip ", "middle": ""}.get(zone.kind, "--region ")
        print(f"  {ZONE_NAMES[zone.kind]}{', on plain black' if zone.on_black else ''}, "
              f"in {zone.share:.0%} of the pictures\n      {option}{zone.option}\n"
              f"      {' · '.join(zone.examples[:4])}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("files", nargs="*", metavar="FILE",
                    help="subtitles or transcripts that lie somewhere else")
    ap.add_argument("--lang", help="language of the film, e.g. ja; several separated by commas")
    ap.add_argument("--no-picture", action="store_true", help="do not look at the picture")
    ap.add_argument("-o", "--output", metavar="FILE.json", help="also save the report as JSON")
    options = ap.parse_args()
    video = Path(options.video)
    info = video_info(video)
    given = [language(code) for code in options.lang.split(",")] if options.lang else []
    missing = [file for file in options.files if not Path(file).is_file()]
    if missing:
        fail(f"No such file: {', '.join(missing)}")

    tracks = {"sound": track_sources(video, "audio"), "subtitles": track_sources(video, "subtitle")}
    look_into_subtitle_tracks(video, tracks["subtitles"])
    files = dict.fromkeys([*files_beside(video), *map(Path, options.files)])
    tracks["files"] = [source for source in map(file_source, files) if source]
    look = None
    if not options.no_picture:
        rerun_with("numpy", how_to_install="python3 -m pip install numpy pillow")
        look = look_at_picture(video, info, given)
    spoken, written, note = languages_of(given, tracks["sound"], look)
    zones = look.zones if look else []

    report = {"video": str(video),
              "picture": {"width": info.width, "height": info.height, "fps": float(info.fps),
                          "duration": round(info.duration, 3), "codec": info.codec},
              **{key: [asdict(source) for source in found] for key, found in tracks.items()},
              "chapters": [{"start": float(chapter["start_time"]),
                            "title": chapter.get("tags", {}).get("title", "")}
                           for chapter in probe(video)["chapters"]],
              "bars": look.bars if look else None,
              "zones": [{**asdict(zone), "region": zone.option} for zone in zones],
              "language": {"spoken": spoken, "written": written}, "language_note": note,
              "route": suggest(video, tracks, zones, spoken, written, can_read=not look or bool(look.reader))}
    print_report(report, tracks, look)
    if options.output:
        print(f"\n→ {write_file(options.output, json.dumps(report, ensure_ascii=False, indent=1))}")
    return 0


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
