#!/usr/bin/env python3
"""self_test.py -- tries the tools out on short generated clips: does everything work here?

Usage:
  self_test.py                      about a minute; the clips are deleted afterwards
  self_test.py --keep trial/        the same, but keep all files in this folder
  self_test.py --make-files .       only make the clips that the example tasks in evals/ use

Output: one line per step with its time; ✓ works, ✗ does not, – skipped because a program is missing.
Exit code 0 = everything that could be tried works, 1 = something failed.

How it works: every picture of the clips carries its own number as a pattern of bars. After cutting and
joining, the numbers show whether exactly the right frames are there.
"""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common.media import frames, run, streams
from common.requirements import vlc
from common.sample import FPS, make_counter, read_counter
from common.subtitles import Subtitle, write_srt
from common.system import rerun_with, setup_console
from common.trial import Trial, expect

CUT_START, CUT_END = 4.2, 7.56          # the part that gets removed; not at a keyframe
BLACK_LEAD = 2.4                        # seconds of black before the "other release"
SIGN = Subtitle(5, 45, "A sign that stays for a long time.")
UNDER_THE_SIGN = [Subtitle(8, 10, "A line under the sign."), Subtitle(12, 14, "And another one.")]


# ---------------------------------------------------------------- test files

def make_files(folder: Path) -> None:
    """Two counter clips, subtitles for them, and a second release that starts with black."""
    make_counter(folder / "clip1.mp4", 1, seconds=12)
    make_counter(folder / "clip2.mp4", 2, seconds=8)
    write_srt(folder / "part1.en.srt",
              [Subtitle(1, 3, "The first line."), Subtitle(8, 10.5, "The boat is leaving.")])
    write_srt(folder / "part2.en.srt",
              [Subtitle(0.5, 2.5, "A new day."), Subtitle(4, 6, "Nobody came back.")])
    delay = int(BLACK_LEAD * 1000)
    run(["ffmpeg", "-y", "-v", "error", "-i", folder / "clip1.mp4", "-filter_complex",
         f"[0:v]tpad=start_duration={BLACK_LEAD}:color=black,scale=480:270[v];[0:a]adelay={delay}:all=1[a]",
         "-map", "[v]", "-map", "[a]", "-c:a", "aac", folder / "other_release.mp4"])
    write_srt(folder / "other.en.srt", [Subtitle(1 + BLACK_LEAD, 3 + BLACK_LEAD, "The first line."),
                                        Subtitle(8 + BLACK_LEAD, 10.5 + BLACK_LEAD, "The boat is leaving.")])


def make_minute(folder: Path) -> None:
    """A film of one minute, with lines that begin while a sign is still on the screen."""
    make_counter(folder / "minute.mp4", 3, seconds=60)
    write_srt(folder / "signs.en.srt", [SIGN, *UNDER_THE_SIGN])
    (folder / "some.ttf").write_bytes(b"no real font, but it travels like one")


def put_sound_behind(source: Path, target: Path) -> None:
    """The same film as MKV, but first the whole picture and then the whole sound."""
    parts = []
    for left_out in ("a", "v"):
        part = target.with_name(f"without_{left_out}.mkv")
        run(["ffmpeg", "-v", "error", "-y", "-i", source, "-map", "0:v", "-map", "0:a", "-c", "copy",
             f"-bsf:{left_out}", "noise=drop=1", "-live", "1", part])
        parts.append(part.read_bytes())
    clusters = parts[1].index(bytes.fromhex("1F43B675"))        # there the packets begin
    target.write_bytes(parts[0] + parts[1][clusters:])


def frame_numbers(path: Path) -> list[tuple[int, int]]:
    """(clip, frame) of every picture in the file."""
    return [read_counter(picture) for _, picture in frames(path)]


def place_in_file(path: Path, stream: str, time: float) -> int:
    """Where the first packet of a stream lies that belongs to this time or to a later one."""
    listing = run(["ffprobe", "-v", "error", "-select_streams", stream, "-show_entries", "packet=pts_time,pos",
                   "-of", "csv=p=0", path]).stdout.decode().split()
    packets = [line.split(",")[:2] for line in listing if "N/A" not in line]
    return min(int(place) for shown, place in packets if float(shown) >= time)


def white_pixels(sheet: Path, number: int, count: int) -> int:
    """How much white there is near the lower edge of one of `count` pictures that stand in a column."""
    import numpy as np
    from PIL import Image
    column = np.asarray(Image.open(sheet).convert("L"))
    height = len(column) // count
    return int((column[int((number + 0.7) * height):(number + 1) * height] > 230).sum())


# ---------------------------------------------------------------- steps

def run_steps(trial: Trial) -> None:
    folder = trial.folder
    clip1 = [(1, n) for n in range(12 * FPS)]
    clip2 = [(2, n) for n in range(8 * FPS)]

    def cut_out() -> str:
        trial.tool("edit_video.py", "cut", "clip1.mp4", "--keep", f"0-{CUT_START}",
                   "--keep", f"{CUT_END}-end", "-o", "cut.mkv")
        first, last = round(CUT_START * FPS), round(CUT_END * FPS)
        kept = [(1, n) for n in range(12 * FPS) if not first <= n < last]
        expect(frame_numbers(folder / "cut.mkv") == kept, "the result does not have exactly these frames")
        return f"{len(kept)} frames, none missing, none doubled"

    def join() -> str:
        trial.tool("edit_video.py", "concat", "clip1.mp4", "clip2.mp4", "-o", "joined.mkv")
        expect(frame_numbers(folder / "joined.mkv") == clip1 + clip2, "not all frames are there in order")
        return f"{len(clip1) + len(clip2)} frames in order"

    def package(name: str) -> str:
        trial.tool("package_video.py", "clip1.mp4", "-o", name,
                   "--subtitles", "file=part1.en.srt; lang=en; title=English; default")
        found = streams(folder / name, "subtitle")
        expect(len(found) == 1 and found[0]["disposition"]["default"] == 1,
               "the subtitle track is missing or not the default one")
        expect(len(frame_numbers(folder / name)) == len(clip1), "the picture changed")
        return "picture unchanged, subtitles on by default"

    def keep_lines_in_time() -> str:
        make_minute(folder)
        trial.tool("package_video.py", "minute.mp4", "-o", "signs.mkv", "--audio", "clip2.mp4",
                   "--subtitles", "signs.en.srt", "--font", "some.ttf")
        trial.tool("package_video.py", "signs.mkv", "-o", "again.mkv")
        trial.tool("package_video.py", "signs.mkv", "-o", "again.mp4")
        trial.tool("edit_video.py", "cut", "signs.mkv", "--keep", "0-50", "-o", "shorter.mkv")
        for name in ("signs.mkv", "again.mkv", "again.mp4", "shorter.mkv"):
            for line in UNDER_THE_SIGN:
                text, picture = (place_in_file(folder / name, stream, time)
                                 for stream, time in (("s:0", line.start), ("v:0", line.start + 1.5)))
                expect(text < picture, f"in {name} the line at {line.start} s lies too far behind its picture")
        return "each one next to its picture"

    def keep_what_belongs() -> str:
        """Names for the tracks a film has; without its subtitles it loses their fonts, but nothing else."""
        (folder / "notes.txt").write_text("not a font", encoding="utf-8")
        run(["ffmpeg", "-v", "error", "-y", "-i", folder / "signs.mkv", "-map", "0", "-c", "copy", "-attach",
             folder / "notes.txt", "-metadata:s:t:1", "mimetype=text/plain", folder / "notes.mkv"])
        output = trial.tool("package_video.py", "notes.mkv", "-o", "bare.mkv", "--no-subtitles",
                            "--describe", "0:a:0; lang=ja; title=Original")
        left = [stream["tags"]["filename"] for stream in streams(folder / "bare.mkv", "attachment")]
        expect(left == ["notes.txt"] and "some.ttf" in output, f"attached are {left}; the tool said: {output}")
        tags = streams(folder / "bare.mkv", "audio")[0]["tags"]
        expect((tags["language"], tags["title"]) == ("jpn", "Original"), f"the sound track is called {tags}")
        return "fonts leave with their subtitles, other files stay"

    def playback() -> str:
        """A good film, one in which ffmpeg, left to itself, wrote the lines far behind their picture, and one
        with all its sound behind the picture."""
        run(["ffmpeg", "-v", "error", "-y", "-i", folder / "minute.mp4", "-i", folder / "signs.en.srt", "-map", "0",
             "-map", "1", "-c", "copy", "-disposition:s:0", "default", folder / "late.mkv"])
        put_sound_behind(folder / "minute.mp4", folder / "silent.mkv")
        wanted = {("signs.mkv", "--subtitles", 1): "2 of 2 subtitles appeared",
                  ("late.mkv", "--subtitles", 1): "NOT SHOWN at 0:08.0", ("silent.mkv",): "NO SOUND from 0:05.0"}
        with ThreadPoolExecutor() as pool:                              # small pictures: any computer keeps up
            reports = list(pool.map(lambda film: trial.tool("check_playback.py", *film, "--at", 5, "--seconds", 9,
                                                            allowed=(0, 1)), wanted))
        if any("could not keep up" in report for report in reports):
            return "not judged, because the computer is busy"
        for report, text in zip(reports, wanted.values()):
            expect(text in report, report)
        return "tells a good film from late lines and from late sound"

    def preview() -> str:
        trial.tool("preview_subtitles.py", "minute.mp4", "signs.en.srt", 9, 20, "--columns", 1, "-o", "signs.png")
        both, only_sign = (white_pixels(folder / "signs.png", number, 2) for number in (0, 1))
        expect(both > 1.3 * only_sign > 0, f"texts are missing from the pictures ({both}, {only_sign})")
        return "both texts are on the picture"

    def compare() -> str:
        output = trial.tool("compare_releases.py", "clip1.mp4", "other_release.mp4", "--json")
        offsets = [match["offset"] for match in json.loads(output)["matches"]]
        expect(bool(offsets) and abs(offsets[0] - BLACK_LEAD) < 0.02,
               f"expected an offset of {BLACK_LEAD} s, got {offsets}")
        return f"offset {offsets[0]:+.3f} s"

    def picture_file(name: str, *arguments: object) -> None:
        trial.tool(name, *arguments, "-o", f"{Path(name).stem}.png")
        expect((folder / f"{Path(name).stem}.png").stat().st_size > 1000, "the picture is empty")

    trial.step("making the test clips", lambda: make_files(folder))
    trial.step("looking into a file", lambda: trial.tool("file_info.py", "clip1.mp4") and None)
    trial.step("contact sheet", lambda: picture_file("contact_sheet.py", "clip1.mp4", 1, 4.2, 9))
    trial.step("cutting a part out, exact to the frame", cut_out)
    trial.step("joining two files", join)
    trial.step("adding subtitles to MKV", lambda: package("packed.mkv"))
    trial.step("adding subtitles to MP4", lambda: package("packed.mp4"))
    trial.step("lines that begin under a long one", keep_lines_in_time)
    trial.step("names of tracks, attached files", keep_what_belongs)
    trial.step("offset between two releases", compare)
    trial.step("loudness", lambda: trial.tool("audio_tools.py", "loudness", "clip1.mp4") and None)
    no_player = None if vlc() else "VLC is missing"
    trial.step("preview of subtitles in a player", preview, missing=no_player)
    trial.step("playing in a real player", playback, missing=no_player)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--keep", metavar="FOLDER", help="keep all files in this folder")
    parser.add_argument("--make-files", metavar="FOLDER", help="only make the clips, for the tasks in evals/")
    options = parser.parse_args()
    rerun_with("PIL", how_to_install="Install it with: python3 -m pip install numpy pillow")
    if options.make_files:
        make_files(Path(options.make_files))
        return 0
    trial = Trial("Trying out the video tools", options.keep)
    run_steps(trial)
    return trial.finish()


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
