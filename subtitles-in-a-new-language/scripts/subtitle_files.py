#!/usr/bin/env python3
"""subtitle_files.py -- work on subtitle files: take them out of a film, convert, shift, measure, compare.

Usage:
  subtitle_files.py extract movie.mkv                            which subtitle tracks the film has
  subtitle_files.py extract movie.mkv --track 0:s:1              one text track, in its own format
  subtitle_files.py extract movie.mkv --track 0:s:2 --on-black movie.pictures.mkv
                                                                 picture subtitles as a film for OCR
  subtitle_files.py offset movie.de.srt --against movie.mkv      is it in time? how to repair it?
  subtitle_files.py shift movie.de.srt -o repaired.de.srt --by -1.8
  subtitle_files.py convert old.srt movie.uk.vtt --encoding cp1251
  subtitle_files.py wrap movie.de.srt -o wrapped.de.srt --lang de
  subtitle_files.py flatten movie.de.srt -o flat.de.srt          no two subtitles at the same time
  subtitle_files.py side-by-side ja=movie.ja.srt asr=movie.asr.srt en=movie.en.ass --start 10:00 --end 12:00

Input: SRT, VTT, ASS, SSA, and the JSON files of these tools (a transcript, cues).
Output: a new file. The source stays as it is, and an older result is replaced only with --overwrite.
`extract` without --track, `offset` and `side-by-side` only print. `COMMAND --help` lists the options.

How it works:
  Subtitles inside a film are either text or small pictures (Blu-ray, DVD, television). Pictures have no
  letters to copy, so --on-black shows them on a black background at their own times, exact to the frame,
  and read_burned_subtitles.py --mode bar reads that film.
  `offset` compares when things begin, not what they say. So the other file may be in any language, may be a
  transcript, or may be the film itself: then the moments when the sound rises are used, which needs no
  transcript and takes seconds. It recognises a constant shift, another speed (25 against 23.976 frames per
  second) and parts cut out or added. Confidence compares the best position with the next best one: it is
  below 0.25 for files that have nothing in common and mostly 0.4 to 0.9 for files that belong together.
"""
from __future__ import annotations

import argparse
import codecs
import html
import json
import math
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from common.languages import TABLE, Language, language, script_of, text_length, wrap
from common.media import audio, clock, has_encoder, parse_time, run, streams, tool, video_info
from common.subtitles import (ASS_TAG, BOTTOM, HTML_TAG, TIME, Subtitle, ass_time, flatten, plain_text,
                              read_subtitles, read_text, srt_time, write_srt, write_vtt)
from common.system import Progress, command_line, fail, rerun_with, setup_console, write_file

rerun_with("numpy", how_to_install="python3 -m pip install numpy")          # another Python may have it

import numpy as np                                                          # noqa: E402
from speech.alignment import CLEAR, Alignment, align, beginnings_of_subtitles       # noqa: E402
from speech.sound import rises, sound_level                                 # noqa: E402

SCRIPTS = Path(__file__).resolve().parent
# files with subtitles or a transcript; anything else is taken for a film or a sound recording
SUBTITLE_FILES = (".srt", ".vtt", ".ass", ".ssa", ".json")


# ---------------------------------------------------------------- reading and writing

def encoding_for(path: Path, wish: str) -> str:
    """The user's --encoding counts only for files that are not Unicode, so old and new ones can be mixed."""
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return ""
    try:
        raw.decode("utf-8")
        return ""
    except UnicodeDecodeError:
        if not wish:
            print(f"Note: {path.name} is not in UTF-8 and was read as Western European. "
                  f"If letters look wrong, add --encoding (cp1250, cp1251, gb18030, shift_jis…).")
            return ""
    try:
        codecs.lookup(wish)
    except LookupError:
        fail(f"Unknown encoding \"{wish}\" (examples: cp1250, cp1251, gb18030, shift_jis)", 2)
    return wish


def load(path: str | Path, encoding: str = "") -> list[Subtitle]:
    """Subtitles from a subtitle file or from the JSON of a transcript or of cues."""
    path = Path(path)
    if not path.is_file():
        fail(f"No such file: {path}")
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return [Subtitle(line["start"], line["end"], line["text"], position=line.get("position", BOTTOM),
                             number=line.get("n", i))
                    for i, line in enumerate(data["segments"] if "segments" in data else data["cues"], 1)
                    if not line.get("suspicious")]
        except (ValueError, KeyError, TypeError, AttributeError):
            fail(f"{path} is neither a transcript of transcribe.py nor a file of cues.py")
    subtitles = read_subtitles(path, encoding_for(path, encoding))
    if path.suffix.lower() == ".vtt":                       # VTT writes "&amp;" for "&"
        subtitles = [replace(s, text=html.unescape(s.text)) for s in subtitles]
    return subtitles


def check_target(target: str, source: str, overwrite: bool) -> None:
    """A result never replaces its own source, and an older result only when the user asks for it."""
    if not Path(target).exists():
        return
    if Path(source).exists() and os.path.samefile(target, source):
        fail(f"{target} is the source file; choose another name with -o", 2)
    if not overwrite:
        fail(f"{target} exists already; add --overwrite to replace it")


def save(target: str, subtitles: list[Subtitle], source: str, overwrite: bool) -> None:
    """Write SRT or VTT, whichever the name of the result asks for."""
    writer = {".srt": write_srt, ".vtt": write_vtt}.get(Path(target).suffix.lower())
    if not writer:
        fail(f"{target}: the result must be .srt or .vtt (style.py makes styled .ass files)", 2)
    check_target(target, source, overwrite)
    writer(target, subtitles)
    print(f"{target}: {len(subtitles)} subtitles")


# ---------------------------------------------------------------- extract

# text formats inside films and the file each one gives; only the first four are copied unchanged
TEXTS = {"subrip": "srt", "ass": "ass", "ssa": "ass", "webvtt": "vtt",
         "mov_text": "srt", "text": "srt", "eia_608": "srt", "subviewer": "srt", "microdvd": "srt"}
COPIED = ("subrip", "ass", "ssa", "webvtt")
PICTURES = {"hdmv_pgs_subtitle": "Blu-ray", "dvd_subtitle": "DVD", "dvb_subtitle": "television",
            "xsub": "DivX"}
CLEARS_SCREEN = 100     # bytes: a smaller packet carries no picture, it only ends the previous one


@dataclass
class Track:
    """One subtitle track of a film."""
    name: str               # the way ffmpeg calls it: "0:s:0" is the first subtitle track
    stream: dict

    @property
    def codec(self) -> str:
        return self.stream.get("codec_name", "?")

    @property
    def language(self) -> str:
        """Code from the language table, the file's own code if the table lacks it, or "" if there is none."""
        tag = self.stream.get("tags", {}).get("language", "und").lower()
        known = {name for code, data in TABLE["languages"].items()
                 for name in (code, data["iso3"], data.get("iso3b"))}
        return language(tag).code if tag in known else "" if tag == "und" else tag


def subtitle_tracks(video: str) -> list[Track]:
    return [Track(f"0:s:{i}", stream) for i, stream in enumerate(streams(video, "subtitle"))]


def find_track(video: str, name: str) -> Track:
    """The track the user means: "0:s:1" is the second subtitle track, "0:4" stream number 4 of the file."""
    for track in subtitle_tracks(video):
        if name in (track.name, f"0:{track.stream['index']}"):
            return track
    fail(f"{Path(video).name} has no subtitle track {name}; `extract` without --track lists them", 2)


def copy_text_tracks(video: str, tracks: list[Track], folder: str) -> dict[str, Path]:
    """All tracks in one pass, because ffmpeg has to read the whole film for them. -> {track name: file}"""
    files = {track.name: Path(folder) / f"{i}.{TEXTS[track.codec]}" for i, track in enumerate(tracks)}
    command = ["ffmpeg", "-v", "error", "-nostdin", "-i", video]
    for track in tracks:
        codec = "copy" if track.codec in COPIED else "srt"
        command += ["-map", f"0:{track.stream['index']}", "-c:s", codec, files[track.name]]
    run(command)
    return files


def packets_of_tracks(video: str) -> dict[int, list[tuple[float, float, int]]]:
    """(time, duration, bytes) of all packets of every subtitle track, by stream number, in one pass.
    The duration is 0 when the file does not say how long a subtitle stays."""
    listing = run(["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries",
                   "packet=stream_index,pts_time,duration_time,size", "-of", "json", video]).stdout
    packets: dict[int, list[tuple[float, float, int]]] = {}
    for p in json.loads(listing).get("packets", []):
        if "pts_time" in p:
            values = float(p["pts_time"]), float(p.get("duration_time", 0)), int(p["size"])
            packets.setdefault(p["stream_index"], []).append(values)
    return packets


def number_of_pictures(packets: list[tuple[float, float, int]]) -> int:
    return sum(size > CLEARS_SCREEN for _, _, size in packets)


def text_content(file: Path) -> str:
    """Number of subtitles in an extracted track and one from its middle, to see what the track is."""
    if not re.search(r"-->|^Dialogue:", file.read_text(encoding="utf-8", errors="replace"), re.M):
        return "empty"
    found = load(file)
    example = plain_text(found[len(found) // 2].text).replace("\n", " / ")
    return f"{file.suffix[1:].upper()}, {len(found)} subtitles, e.g. \"{example[:60]}\""


def list_tracks(video: str) -> int:
    """What the film offers: language, kind, number of subtitles, an example and the title of each track."""
    tracks = subtitle_tracks(video)
    if not tracks:
        print(f"{Path(video).name} has no subtitle tracks. "
              f"Text that is part of the picture is a task for read_burned_subtitles.py.")
        return 0
    gigabytes = Path(video).stat().st_size / 2**30
    if gigabytes > 5:
        print(f"Reading the whole film ({gigabytes:.0f} GB)…", flush=True)
    texts = [track for track in tracks if track.codec in TEXTS]
    pictures = packets_of_tracks(video) if len(texts) < len(tracks) else {}
    with tempfile.TemporaryDirectory() as folder:
        files = copy_text_tracks(video, texts, folder) if texts else {}
        for track in tracks:
            if track.codec in TEXTS:
                content = text_content(files[track.name])
            elif track.codec in PICTURES:
                count = number_of_pictures(pictures.get(track.stream["index"], []))
                content = f"pictures ({PICTURES[track.codec]}), {count} subtitles; use --on-black"
            else:
                content = f"format {track.codec}, which cannot be read here"
            title = track.stream.get("tags", {}).get("title", "")
            marks = track.stream.get("disposition", {})
            notes = [mark for mark in ("default", "forced", "hearing_impaired") if marks.get(mark)]
            print(f"  {track.name}  {track.language or '?':<4} {content}"
                  + (f"  [{title}]" if title else "") + (f"  ({', '.join(notes)})" if notes else ""))
    return 0


def extract_text(video: str, track: Track, target: str, overwrite: bool) -> int:
    """One text track in the format it has inside the film."""
    ending = f".{TEXTS[track.codec]}"
    if not target:
        language_or_number = track.language or track.name.replace(":", "")
        target = str(Path(video).with_name(f"{Path(video).stem}.{language_or_number}{ending}"))
    if Path(target).suffix.lower() != ending:
        fail(f"This track gives a {ending} file; use such a name, then `convert` for another format", 2)
    check_target(target, video, overwrite)
    with tempfile.TemporaryDirectory() as folder:
        write_file(target, copy_text_tracks(video, [track], folder)[track.name].read_bytes())
    print(f"{target}: {len(load(target))} subtitles")
    return 0


def run_with_progress(command: list[str], seconds: float, label: str) -> None:
    """Run ffmpeg with a status line every few seconds; it stops together with this program."""
    process = subprocess.Popen([*command[:-1], "-progress", "pipe:1", command[-1]], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
    progress, messages = Progress(label, seconds), []
    try:
        for line in process.stdout:
            done = re.match(r"out_time_us=(\d+)", line)
            if done:
                progress.update(int(done[1]) / 1e6)
            elif not re.match(r"\w+=", line):
                messages.append(line)
        if process.wait():
            fail("ffmpeg stopped:\n" + "".join(messages)[-1500:])
    finally:
        process.kill()
        process.wait()


def draw_on_black(video: str, track: Track, target: str, overwrite: bool) -> int:
    """Picture subtitles as a film: every picture appears in the first frame at or after its own time."""
    check_target(target, video, overwrite)
    packets = packets_of_tracks(video).get(track.stream["index"])
    if not packets:
        fail(f"Track {track.name} is empty")
    last, shown, _ = packets[-1]
    length = last + (shown if 0 < shown < 60 else 1)        # some files give no duration or an endless one
    fps = streams(video, "video") and video_info(video).fps or 25
    # The subtitle stream itself becomes the picture; `premultiply` turns its transparent parts black.
    chain = (f"[0:{track.stream['index']}]format=gbrap,premultiply=inplace=1,"
             f"fps={fps}:start_time=0:round=up,format=yuv420p[picture]")
    codec = ["libx264", "-preset", "veryfast", "-crf", "12"] if has_encoder("libx264") else ["ffv1"]
    temporary = Path(target).with_name(f".{Path(target).stem}.tmp.mkv")
    command = [tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", video, "-filter_complex", chain,
               "-map", "[picture]", "-t", f"{length:.3f}", "-c:v", *codec, str(temporary)]
    try:
        run_with_progress(command, length, "drawing")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    halves = ["--region", "0%:50%:100%:50%", "--region", "0%:0%:100%:50%"]
    print(f"{target}: {number_of_pictures(packets)} subtitles on black, {clock(length)}. To read them:\n  "
          + command_line(SCRIPTS / "read_burned_subtitles.py", target, "--mode", "bar", *halves,
                         "--lang", track.language or "LANGUAGE", "-o", "RESULT.srt"))
    return 0


def cmd_extract(options: argparse.Namespace) -> int:
    if not options.track:
        return list_tracks(options.video)
    track = find_track(options.video, options.track)
    if track.codec in TEXTS and not options.on_black:
        return extract_text(options.video, track, options.output, options.overwrite)
    if track.codec in PICTURES and options.on_black:
        return draw_on_black(options.video, track, options.on_black, options.overwrite)
    if track.codec in PICTURES:
        fail(f"Track {track.name} consists of pictures ({PICTURES[track.codec]}), not letters. "
             f"Use --on-black RESULT.mkv, then read_burned_subtitles.py.", 2)
    if track.codec in TEXTS:
        fail(f"Track {track.name} is text already; extract it without --on-black", 2)
    fail(f"Track {track.name} has the format {track.codec}, which cannot be read here")


# ---------------------------------------------------------------- convert, wrap, flatten

def simple_markup(text: str, for_web: bool) -> str:
    """Italics, bold and underline are all that SRT and VTT have in common; ASS codes become such tags."""
    def as_tags(codes: re.Match) -> str:
        found = re.findall(r"\\([ibu])([01])(?=[\\}])", codes[0])
        return "".join(f"<{'' if on == '1' else '/'}{letter}>" for letter, on in found)

    text = ASS_TAG.sub(as_tags, text)
    kept = r"</?[biu]>" if for_web else r"</?[biu]>|</?font\b[^>]*>"
    text = HTML_TAG.sub(lambda tag: tag[0] if re.fullmatch(kept, tag[0], re.I) else "", text)
    for letter in "ibu":                                    # ASS leaves codes open until the end of the line
        text += f"</{letter}>" * (text.count(f"<{letter}>") - text.count(f"</{letter}>"))
    if for_web:
        text = re.sub(r"&(?!\w+;)", "&amp;", text)
        text = re.sub(r"<(?!/?[biu]>)", "&lt;", text).replace("-->", "--&gt;")
    return text.strip()


def join_pieces(subtitles: list[Subtitle]) -> list[Subtitle]:
    """An animated sign in an ASS file is a row of short copies of one text; a viewer needs it once."""
    result: list[Subtitle] = []
    latest: dict[tuple, Subtitle] = {}
    for subtitle in subtitles:
        key = (plain_text(subtitle.text), subtitle.position)
        if key in latest and subtitle.start <= latest[key].end + 0.05:
            latest[key].end = max(latest[key].end, subtitle.end)
        else:
            latest[key] = replace(subtitle)
            result.append(latest[key])
    return result


def cmd_convert(options: argparse.Namespace) -> int:
    check_target(options.target, options.source, options.overwrite)
    subtitles = load(options.source, options.encoding)
    if Path(options.source).suffix.lower() in (".ass", ".ssa"):
        subtitles = join_pieces(subtitles)
    for_web = Path(options.target).suffix.lower() == ".vtt"
    subtitles = [replace(s, text=simple_markup(s.text, for_web)) for s in subtitles]
    save(options.target, [s for s in subtitles if plain_text(s.text)], options.source, options.overwrite)
    return 0


def joined_lines(lines: list[str]) -> str:
    """Lines as one text, with a space between them unless the script is written without spaces."""
    text = lines[0]
    for line in lines[1:]:
        without_space = {script_of(text[-1:] or " "), script_of(line[:1] or " ")} <= {"Hani", "Kana"}
        text += line if without_space else f" {line}"
    return text


def wrapped(text: str, lang: Language, limit: int) -> str:
    """A subtitle whose lines all fit stays untouched; otherwise its text is broken anew."""
    lines = [line.strip() for line in text.split("\n")]
    if all(text_length(line, lang) <= limit for line in lines):
        return text
    # A space inside <font color=…> is no place for a line break, so it is hidden meanwhile.
    def hide(tag: re.Match) -> str:
        return tag[0].replace(" ", "\uE000")

    two_people = sum(plain_text(line)[:1] in ("-", "–", "—") for line in lines) >= 2
    parts = lines if two_people else [joined_lines(lines)]
    parts = [wrap(HTML_TAG.sub(hide, ASS_TAG.sub(hide, part)), lang, limit) for part in parts]
    return "\n".join(parts).replace("\uE000", " ")


def cmd_wrap(options: argparse.Namespace) -> int:
    check_target(options.output, options.source, options.overwrite)
    lang = language(options.lang)
    limit = options.line or lang.line
    before = load(options.source, options.encoding)
    after = [replace(s, text=wrapped(s.text, lang, limit)) for s in before]
    save(options.output, after, options.source, options.overwrite)
    print(f"  {sum(a.text != b.text for a, b in zip(after, before))} of them with new line breaks")
    too_long = [s for s in after if s.text.count("\n") > 1
                or max(text_length(line, lang) for line in s.text.split("\n")) > limit]
    if too_long:
        print(f"  {len(too_long)} do not fit in two lines of {limit} characters; only a shorter text helps:")
        for s in too_long[:20]:
            text = plain_text(s.text).replace("\n", " / ")
            print(f"    #{s.number} {clock(s.start)}  {text_length(s.text, lang):.0f} characters: {text}")
    return 0


def cmd_flatten(options: argparse.Namespace) -> int:
    save(options.output, flatten(load(options.source, options.encoding)), options.source, options.overwrite)
    return 0


# ---------------------------------------------------------------- shift

def parse_ratio(text: str) -> float:
    """"25/23.976" or "1.0427" -> number."""
    top, _, bottom = text.partition("/")
    try:
        ratio = float(top) / float(bottom or 1)
    except (ValueError, ZeroDivisionError):
        ratio = 0.0
    if not 0.5 <= ratio <= 2:
        fail(f"--times {text}: expected a ratio of two speeds, such as 25/23.976 or 1.0427", 2)
    return ratio


def parse_shift(text: str) -> float:
    """"-1.8" or "-1:02.5" -> seconds. "out" moves endlessly far to the front, so it is left out."""
    return -math.inf if text == "out" else parse_time(text)


@dataclass
class Shift:
    """New times: old × speed + by. Several shifts apply from different moments on."""
    speed: float
    steps: list[tuple[float, float]]        # (from this old time on, seconds to add), ascending

    def __call__(self, seconds: float, start: float) -> float:
        """The new time; `start` is the old start of the subtitle, which decides on the step."""
        added = [by for since, by in self.steps if start >= since - 0.0005]
        return seconds * self.speed + added[-1] if added else seconds


def seconds_of(time: re.Match) -> float:
    """The number of seconds in a time found by TIME."""
    hours, minutes, whole, fraction = time.groups()
    return int(hours or 0) * 3600 + int(minutes) * 60 + int(whole) + float(f"0.{fraction}")


def shifted_block(block: str, is_ass: bool, shift: Shift) -> str | None:
    """One subtitle as written in the file, with new times; None when it would end before the film begins.

    Only the times change, so styles, numbers and markup stay exactly as they were."""
    lines = block.split("\n")
    place = next(i for i, line in enumerate(lines) if "-->" in line or is_ass)
    start, end = (seconds_of(time) for time in list(TIME.finditer(lines[place]))[:2])
    if shift(end, start) <= 0:
        return None

    def new_time(old: re.Match) -> str:
        moved = shift(seconds_of(old), start)
        return ass_time(moved) if is_ass else srt_time(moved).replace(",", "." if "." in old[0] else ",")

    lines[place] = TIME.sub(new_time, lines[place], count=2)
    if not is_ass:                                          # VTT may give the time of words: <00:01.500>
        in_text = rf"(?<=<){TIME.pattern}(?=>)"
        lines[place + 1:] = [re.sub(in_text, new_time, line) for line in lines[place + 1:]]
    return "\n".join(lines)


def shift_steps(options: argparse.Namespace) -> list[tuple[float, float]]:
    """--from and --by as pairs. The first --by may stand alone; then it counts from the beginning."""
    by, since = options.by or [0.0], options.since or []
    if len(by) - len(since) not in (0, 1):
        fail("Give one --by for every --from; only the first --by may stand alone", 2)
    since = [0.0] * (len(by) - len(since)) + since
    if since != sorted(since):
        fail("Give the --from times in ascending order", 2)
    return list(zip(since, by))


def cmd_shift(options: argparse.Namespace) -> int:
    source, target = Path(options.source), Path(options.output)
    if not source.is_file():
        fail(f"No such file: {source}")
    kind = source.suffix.lower()
    if kind not in (".srt", ".vtt", ".ass", ".ssa") or target.suffix.lower() != kind:
        fail("`shift` works on SRT, VTT, ASS and SSA and keeps the format; `convert` changes it", 2)
    check_target(options.output, options.source, options.overwrite)
    shift = Shift(parse_ratio(options.times), shift_steps(options))
    is_ass = kind in (".ass", ".ssa")
    text = read_text(source, encoding_for(source, options.encoding))
    blocks = text.split("\n") if is_ass else re.split(r"\n[ \t]*\n", text)
    pattern = rf"^(Dialogue|Comment):.*?{TIME.pattern}.*?{TIME.pattern}" if is_ass else \
              rf"{TIME.pattern}\s*-->\s*{TIME.pattern}"
    moved = [shifted_block(block, is_ass, shift) if re.search(pattern, block) else block for block in blocks]
    write_file(target, ("\n" if is_ass else "\n\n").join(block for block in moved if block is not None))
    result = load(target)
    print(f"{target}: {len(result)} subtitles")
    if None in moved:
        print(f"  {moved.count(None)} left out: before the film begins, or in a part marked \"out\"")
    overlaps = [b for a, b in zip(result, result[1:]) if a.end > b.start + 0.05 and a.position == b.position]
    if options.since and overlaps:
        print(f"  {len(overlaps)} begin before the previous one ends, first at {clock(overlaps[0].start)}")
    return 0


# ---------------------------------------------------------------- offset

IN_TIME = 0.25          # seconds: a smaller shift is normal, subtitles often appear just before the voice
SURE = 0.35             # confidence that needs no check by eye


def signal_of(path: str, track: str, encoding: str) -> np.ndarray:
    """Where something begins in the other file: a subtitle or, when it is a film, speech."""
    if Path(path).suffix.lower() in SUBTITLE_FILES:
        return beginnings_of_subtitles(np.array([s.start for s in load(path, encoding)]))
    return rises(sound_level(audio(path, track)))


def in_words(shift: float) -> str:
    if abs(shift) < IN_TIME:
        return f"in time ({-shift:+.2f} s)"
    return f"{abs(shift):.2f} s {'late' if shift < 0 else 'early'}"


def repair_command(source: Path, found: Alignment) -> str:
    """The `shift` command that brings the subtitles in time."""
    steps = [["--from", f"{s.first:.3f}", "--by", f"{s.shift:.2f}"] for s in found.sections]
    parts = [part for step in steps for part in step][2:]   # the first shift counts from the beginning
    speed = [] if found.speed == "1" else ["--times", found.speed]
    result = source.with_name(f"{source.stem}.shifted{source.suffix}")
    return command_line(__file__, "shift", source, "-o", result, *speed, *parts)


def cmd_offset(options: argparse.Namespace) -> int:
    starts = np.array([s.start for s in load(options.source, options.encoding)])
    if len(starts) < 5:
        fail(f"{options.source} has only {len(starts)} subtitles; at least 5 are needed to compare")
    found = align(starts, signal_of(options.against, options.track, options.encoding))
    print(f"{options.source} ({len(starts)} subtitles) compared with {options.against}")
    if found.sections[0].confidence < CLEAR:
        print(f"  No agreement found (confidence {found.sections[0].confidence:.2f}). Probably these files "
              f"do not belong together, or they have only a small part in common.")
        return 1
    several = len(found.sections) > 1
    for s in found.sections:
        place = f"{clock(s.first)} – {clock(s.last)}  " if several else ""
        doubt = "" if s.confidence >= SURE else ", low: check a few places by eye"
        print(f"  {place}{in_words(s.shift)}   confidence {s.confidence:.2f}{doubt}")
    if found.speed != "1":
        print(f"  The speed differs: multiply the times by {found.speed}; the shift counts after that.")
    if several:
        print("  The shift changes, so parts were cut out of one version or added to it.")
    if several or found.speed != "1" or abs(found.sections[0].shift) >= IN_TIME:
        print(f"To repair it:\n  {repair_command(Path(options.source), found)}")
    return 0


# ---------------------------------------------------------------- side by side

def cmd_side_by_side(options: argparse.Namespace) -> int:
    rows = []
    for order, item in enumerate(options.files):
        name, equals, path = item.partition("=")
        if not equals:
            fail(f"\"{item}\": expected NAME=FILE, for example ja=movie.ja.srt", 2)
        rows += [(s.start, order, s.end, name, s) for s in load(path, options.encoding)
                 if s.end > options.start and s.start < options.end]
    rows.sort(key=lambda row: row[:3])
    name_width = max((len(row[3]) for row in rows), default=0)
    silent_since = None
    for start, _, end, name, subtitle in rows:
        if silent_since is not None and start >= silent_since:
            print()                                         # an empty line where all files pause
        silent_since = max(end, silent_since or 0)
        time = f"{clock(start, 2):>10} – {clock(end, 2):<10}"
        text = ("[top] " if subtitle.position >= 7 else "") + plain_text(subtitle.text).replace("\n", " / ")
        print(f"{time} {name:<{name_width}} {subtitle.number:>4}  {text}")
    return 0


# ---------------------------------------------------------------- command line

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = ap.add_subparsers(dest="command", required=True, metavar="COMMAND")
    reading, writing = (argparse.ArgumentParser(add_help=False) for _ in range(2))
    reading.add_argument("--encoding", default="", help="of files that are not UTF-8: cp1250, gb18030…")
    writing.add_argument("--overwrite", action="store_true", help="replace an existing result")

    def command(name: str, action, summary: str, *parents) -> argparse.ArgumentParser:
        parser = commands.add_parser(name, parents=parents, help=summary, description=summary)
        parser.set_defaults(run=action)
        return parser

    extract = command("extract", cmd_extract, "list the subtitle tracks of a film, or take one out", writing)
    extract.add_argument("video")
    extract.add_argument("--track", help="0:s:0 = the first subtitle track; without it the tracks are listed")
    extract.add_argument("-o", "--output", default="", help="default: <film>.<language>.<format>")
    extract.add_argument("--on-black", metavar="RESULT.mkv", help="draw picture subtitles on black, for OCR")

    convert = command("convert", cmd_convert, "SRT, VTT, ASS or SSA to SRT or VTT", reading, writing)
    convert.add_argument("source")
    convert.add_argument("target", help="its ending, .srt or .vtt, selects the format")

    shift = command("shift", cmd_shift, "move the times", reading, writing)
    shift.add_argument("source")
    shift.add_argument("-o", "--output", required=True)
    shift.add_argument("--by", type=parse_shift, action="append", metavar="SECONDS",
                       help="seconds to add; negative = earlier (with minutes: --by=-1:02.5); \"out\" leaves "
                            "the subtitles out")
    shift.add_argument("--times", default="1", help="multiply the times by this first, e.g. 25/23.976")
    shift.add_argument("--from", dest="since", type=parse_time, action="append", metavar="TIME",
                       help="move only subtitles from this time on. --from and --by may be repeated, with "
                            "times as in the source file: --by -3 --from 8:24 --by out --from 9:54 --by -93")

    wrap_ = command("wrap", cmd_wrap, "break lines that are too long, in good places", reading, writing)
    wrap_.add_argument("source")
    wrap_.add_argument("-o", "--output", required=True)
    wrap_.add_argument("--lang", required=True)
    wrap_.add_argument("--line", type=int, default=0, help="characters in a line; default: by language")

    flat = command("flatten", cmd_flatten, "join subtitles that are shown at the same time", reading, writing)
    flat.add_argument("source")
    flat.add_argument("-o", "--output", required=True)

    offset = command("offset", cmd_offset, "find the shift and the speed against another file", reading)
    offset.add_argument("source")
    offset.add_argument("--against", required=True, help="other subtitles, a transcript, or the film itself")
    offset.add_argument("--track", default="0:a:0", help="sound track of the film to compare with")

    side = command("side-by-side", cmd_side_by_side, "show several files together, in order of time", reading)
    side.add_argument("files", nargs="+", metavar="NAME=FILE")
    side.add_argument("--start", type=parse_time, default=0.0)
    side.add_argument("--end", type=parse_time, default=float("inf"))

    options = ap.parse_args()
    return options.run(options)


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
