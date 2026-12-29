#!/usr/bin/env python3
"""edit_video.py -- cut films and join them, exact to the frame, without encoding the whole picture again.

Usage:
  edit_video.py cut lecture.mp4 --keep 0:12-10:33 --keep 12:05-58:40 -o short.mkv
  edit_video.py cut recording.mkv --drop 21:14-25:02 -o "without the break.mkv"          "25:02-end" works too
  edit_video.py concat part1.mp4 part2.mp4 part3.mp4 -o whole.mkv
  edit_video.py list.json plan                  where every piece lands; writes nothing
  edit_video.py list.json -o whole.mkv          all steps: plan, picture, sound, subtitles, join, verify

Output: an MKV file with the sound and text subtitle tracks that all sources have, their chapters and fonts.
It is always MKV, because joins bring their own settings of the decoder, which some players refuse in MP4;
for an MP4 use --reencode and then package_video.py. Exit code 0 = the result was compared with the sources
and is right, 1 = an error or a difference, 3 = the picture cannot be copied, --reencode is up to you.

A list can say more than the shortcuts (they write one with --save-list). Paths in it are relative to the
list, times are seconds or "1:02:03.5", pieces are counted from 0:
  {"sources": {"a": "part1.mkv", "b": "part2.mkv"},
   "pieces": [
     {"source": "a", "start": 12.48, "end": "10:33", "chapter": "Part 1"},
     {"source": "b", "start": 95.2, "end": 1310.0, "black": 1.0, "fade_in": 0.5, "fade_out": 1.0,
      "sound_start": 94.8, "sound_end": 1311.5, "chapter": "Part 2"}],
   "audio":     [{"title": "Commentary", "language": "en", "default": true,
                  "tracks": {"a": "0:a:0", "b": "0:a:0"}}],
   "subtitles": [{"title": "English", "language": "en", "default": true,
                  "tracks": {"a": "part1.en.ass", "b": "0:s:0"}}],
   "labels":    [{"piece": 1, "after": 0.4, "duration": 7,
                  "text": {"en": ["PART 2", "Title"], "*": ["PART 2"]}}]}
  black                      seconds of black picture before the piece
  sound_start, sound_end     the sound may begin before the picture of its piece and end after it
  fade_in, fade_out          seconds, for the sound; picture_fade_in, picture_fade_out: from and to black
  tracks                     a stream of the source ("0:a:1") or a separate file with the same time line
  audio, subtitles           left out = all tracks the sources have in common, [] = none
  labels                     text in the upper right corner, in subtitles of its language ("*" = any other)
  title, note                title of the film; a remark on any entry, shown in the plan

How it works: decoding can start only at a keyframe, and keyframes are seconds apart. So a piece is copied
from its first keyframe to its last complete group of frames; only the frames before and after, with any
black, are encoded, at very high quality and with the settings of the source. This needs H.264 or HEVC with a
steady frame rate, and sources of the same kind; otherwise the tool says what is in the way. --reencode then
encodes everything in the look of the first source, which is slow and costs a little quality. Sound is always
encoded again, because only then is a cut exact to the sample. Finished parts stay in the work folder, so the
same command continues interrupted work.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from functools import cached_property
from pathlib import Path

from common.media import clock, ffmpeg_version, parse_time, probe
from common.requirements import OLDEST_FFMPEG
from common.results import check_target, end_like_ctrl_c
from common.system import fail, remove_appledouble, rerun_with, setup_console, write_file

# The modules below need numpy. When this Python lacks it, the script goes on in one that has it.
rerun_with("numpy", how_to_install="Install it with: python3 -m pip install numpy")

from editing.checking import check
from editing.cut_list import build_film, read_list
from editing.film import Film, Source, Track
from editing.joining import chapters, join
from editing.look import NAMES, common_look, look_of, obstacles
from editing.parts import Part, plan_parts
from editing.picture import make_parts
from editing.sound import make_sound
from editing.subtitle_tracks import make_subtitles

STEPS = ("plan", "picture", "sound", "subtitles", "join", "verify")


# ---------------------------------------------------------------- shortcuts: a list made from arguments

def named(files: list[Path]) -> dict[str, str]:
    """Sources named after their files, with a number when two files have the same name."""
    sources: dict[str, str] = {}
    for file in files:
        name, number = file.stem, 2
        while name in sources:
            name, number = f"{file.stem} {number}", number + 1
        sources[name] = str(file.expanduser().resolve())
    return sources


def time_range(text: str) -> tuple[float, float | None]:
    """"2:30-10:00" -> (150.0, 600.0); "2:30-end" or "2:30-" goes to the end of the film (None)."""
    match = re.fullmatch(r"\s*(start|[\d:.,]*)\s*-\s*(end|[\d:.,]*)\s*", text)
    if not match or not (match[1] or match[2]):
        fail(f"Cannot read the range \"{text}\" (examples: 2:30-10:00, 95.2-120, 58:40-end)", 2)
    start = 0.0 if match[1] in ("", "start") else parse_time(match[1])
    end = None if match[2] in ("", "end") else parse_time(match[2])
    if end is not None and end <= start:
        fail(f"The range \"{text}\" ends before it starts", 2)
    return start, end


def all_but(dropped: list[tuple], end_of_film: float) -> list[tuple]:
    """The ranges of a film that remain without the given ones."""
    kept, position = [], 0.0
    for start, end in sorted(dropped, key=lambda part: part[0]):
        if start > position:
            kept.append((position, start))
        position = max(position, end_of_film if end is None else end)
    return kept + ([(position, None)] if position < end_of_film else [])


def list_for_cut(file: Path, keep: list[str], drop: list[str]) -> dict:
    sources = named([file])
    name, path = next(iter(sources.items()))
    ranges = [time_range(text) for text in keep or drop]
    if drop:
        ranges = all_but(ranges, Source(name, Path(path)).end)
    if not ranges:
        fail("Nothing would be left of the film", 2)
    pieces = [{"source": name, "start": start, "end": end} for start, end in ranges]
    return {"sources": sources, "pieces": pieces}


def list_for_concat(files: list[Path]) -> dict:
    """Whole files one after another. Each becomes a chapter, unless the files have chapters of their own."""
    sources = named(files)
    pieces = [{"source": name} for name in sources]
    if not any(probe(path).get("chapters") for path in sources.values()):
        pieces = [{"source": name, "chapter": name} for name in sources]
    return {"sources": sources, "pieces": pieces}


# ---------------------------------------------------------------- the work

class Job:
    """One film being made. Whatever a step needs is prepared when it is first asked for."""

    def __init__(self, film: Film, result: Path | None, work: Path | None, encode_all: bool):
        self.film, self.result, self.work, self.encode_all = film, result, work, encode_all

    @cached_property
    def plan(self) -> list[Part]:
        return plan_parts(self.film, self.encode_all)

    @cached_property
    def picture(self) -> list[Part]:
        make_parts(self.plan, self.film, self.work, self.encode_all)
        return self.plan

    @cached_property
    def sound(self) -> list[Path]:
        return make_sound(self.film, self.work)

    @cached_property
    def subtitles(self) -> list[tuple[Track, Path]]:
        return make_subtitles(self.film, self.work)

    def join(self) -> None:
        join(self.film, self.picture, self.sound, self.subtitles, self.result, self.work)
        size = self.result.stat().st_size / 1e6
        print(f"Written: {self.result} ({size:.1f} MB, {clock(self.film.seconds, 2)})")

    def verify(self) -> bool:
        """Compare the result with the sources; True = it is right."""
        if not self.result.is_file():
            fail(f"There is no {self.result} to check")
        problems = check(self.film, self.plan, self.encode_all, self.result, self.subtitles, self.work)
        for problem in problems:
            print(f"  PROBLEM: {problem}")
        print("Check: " + (f"{len(problems)} problems" if problems else "everything is right"))
        return not problems


def run_steps(job: Job, steps: list[str], temporary: bool) -> int:
    """Do the chosen steps in order. A temporary work folder disappears when the result has proved right."""
    job.work.mkdir(parents=True, exist_ok=True)
    is_right = True
    for step in STEPS[1:]:
        if step not in steps:
            continue
        if step == "join":
            job.join()
        elif step == "verify":
            is_right = job.verify()
        else:
            getattr(job, step)
    remove_appledouble(job.work)
    if temporary and is_right:
        shutil.rmtree(job.work, ignore_errors=True)
    elif "join" in steps:
        size = sum(file.stat().st_size for file in job.work.iterdir()) / 1e6
        print(f"The work folder may be deleted; keeping it makes a changed list faster: "
              f"{job.work} ({size:.1f} MB)")
    return 0 if is_right else 1


# ---------------------------------------------------------------- the plan

def described(track: Track, film: Film) -> str:
    """Title, language and origin of a track in one line."""
    origins = ", ".join(f"{name}: {stream if path == film.sources[name].path else path.name}"
                        for name, (path, stream) in track.inputs.items() if name in film.sources)
    names = [track.title or "(no title)", f"[{track.language}]" if track.language else "",
             "(default)" if track.default else ""]
    return f"{' '.join(filter(None, names))}; {origins or 'labels only'}"


def show_plan(job: Job) -> None:
    """Print where every piece lands and how much of the picture is copied."""
    film, fps = job.film, float(job.film.fps)
    copied = [(part.position, part.position + part.count) for part in job.plan if part.copied]
    print("no.  in the result  source and range")
    for piece in film.pieces:
        first, last = piece.position, piece.position + piece.count
        same = sum(max(0, min(last, end) - max(first, start)) for start, end in copied)
        begins = min((max(first, start) for start, end in copied if start < last and end > first), default=last)
        waits = f", from the keyframe at {clock(piece.start + (begins - first) / fps, 2)} on"
        black = f"after {piece.black / fps:.2f} s of black" if piece.black else ""
        print(f"{piece.number:3}  {clock(first / fps, 2):>13}  {piece.source.name} {clock(piece.start, 2)} – "
              f"{clock(piece.end, 2)} ({100 * same / piece.count:.1f}% copied"
              f"{waits if first < begins < last else ''})"
              + "".join(f"; {extra}" for extra in (black, piece.chapter, piece.note) if extra))
    look = common_look(film) if job.encode_all else look_of(film.pieces[0].source)
    encoded = film.count - sum(end - start for start, end in copied)
    print(f"Together {clock(film.seconds, 2)}: {film.count} frames, {NAMES.get(look.codec, look.codec)} "
          f"{look.width}x{look.height}, {fps:.3f} per second; {encoded} of them encoded again")
    for kind, tracks in (("sound", film.audio), ("subtitles", film.subtitles)):
        for number, track in enumerate(tracks, 1):
            print(f"{kind} {number}: {described(track, film)}")
    marks = chapters(film)
    if marks:
        print("chapters: " + "; ".join(f"{clock(time)} {title}" for time, title in marks))


# ---------------------------------------------------------------- the command line

def parse_arguments(arguments: list[str]) -> argparse.Namespace:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-o", "--output", type=Path, metavar="RESULT.mkv", help="the finished film")
    common.add_argument("--work", type=Path, metavar="FOLDER",
                        help="folder for parts of the film (default: RESULT.work next to the result)")
    common.add_argument("--reencode", action="store_true",
                        help="encode the whole picture; needed when sources differ or the frame rate varies")
    common.add_argument("--overwrite", action="store_true", help="replace an existing result")
    shortcut = argparse.ArgumentParser(add_help=False)
    shortcut.add_argument("--plan", action="store_true", help="only show where every piece would land")
    shortcut.add_argument("--save-list", type=Path, metavar="LIST.json", help="only write a list, to edit it")

    mode = arguments[0] if arguments and arguments[0] in ("cut", "concat") else "list"
    if mode == "cut":
        parser = argparse.ArgumentParser(prog="edit_video.py cut", parents=[common, shortcut],
                                         description="Keep some parts of a film, or take some out.")
        parser.add_argument("file", type=Path)
        choice = parser.add_mutually_exclusive_group(required=True)
        choice.add_argument("--keep", action="append", default=[], metavar="FROM-TO", help="may be repeated")
        choice.add_argument("--drop", action="append", default=[], metavar="FROM-TO", help="may be repeated")
    elif mode == "concat":
        parser = argparse.ArgumentParser(prog="edit_video.py concat", parents=[common, shortcut],
                                         description="Join whole files, one after another.")
        parser.add_argument("files", type=Path, nargs="+")
    else:
        parser = argparse.ArgumentParser(description=__doc__, parents=[common],
                                         formatter_class=argparse.RawDescriptionHelpFormatter)
        parser.add_argument("list", type=Path, help="LIST.json, or one of the words: cut, concat")
        parser.add_argument("steps", nargs="*", metavar="step", help=", ".join(STEPS) + " (default: all)")
    options = parser.parse_args(arguments if mode == "list" else arguments[1:])
    options.mode = mode
    for step in options.steps if mode == "list" else ():
        if step not in STEPS:
            parser.error(f"unknown step \"{step}\"; steps are: {', '.join(STEPS)}")
    return options


def main() -> int:
    options = parse_arguments(sys.argv[1:])
    if ffmpeg_version() < OLDEST_FFMPEG:
        fail(f"ffmpeg {'.'.join(map(str, OLDEST_FFMPEG))} or newer is needed. "
             f"scripts/check_setup.py shows how to install it.")
    if options.mode == "list":
        data, folder = read_list(options.list), options.list.resolve().parent
        steps = options.steps or list(STEPS)
    else:
        data = (list_for_cut(options.file, options.keep, options.drop) if options.mode == "cut"
                else list_for_concat(options.files))
        folder, steps = Path.cwd(), ["plan"] if options.plan else list(STEPS)
        if options.save_list:
            check_target(options.save_list.expanduser().resolve(), [], options.overwrite)
            text = json.dumps(data, ensure_ascii=False, indent=1)
            print(f"Written: {write_file(options.save_list, text + chr(10))}")
            return 0

    result = options.output.expanduser().resolve() if options.output else None
    if steps != ["plan"] and (not result or result.suffix.lower() != ".mkv"):
        fail("Name the result with -o, for example -o film.mkv (always MKV, see --help)", 2)
    film = build_film(data, folder)
    if "join" in steps:
        used = {source.path for source in film.sources.values()}
        used |= {path for track in film.audio + film.subtitles for path, _ in track.inputs.values()}
        check_target(result, list(used), options.overwrite)
    reasons = [] if options.reencode else obstacles(film)
    if reasons:
        print("The picture cannot be copied as it is:\n  " + "\n  ".join(reasons)
              + "\nRun the same command with --reencode to encode the whole picture again.")
        return 3
    work = result.with_suffix(".work") if result else None
    if options.work:
        work = options.work.expanduser().resolve()
    job = Job(film, result, work, options.reencode)
    if "plan" in steps:
        show_plan(job)
    if steps == ["plan"]:
        return 0
    return run_steps(job, steps, temporary=options.mode != "list" and not options.work)


if __name__ == "__main__":
    setup_console()
    sys.stdout.reconfigure(line_buffering=True)         # messages keep their order when written to a file
    end_like_ctrl_c()
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        fail("\nInterrupted. The same command continues where it stopped.")
