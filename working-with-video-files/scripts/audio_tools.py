#!/usr/bin/env python3
"""audio_tools.py -- how loud the audio tracks are, one track as a file, loudness brought to a given level.

Usage:
  audio_tools.py loudness movie.mkv                                     every track: loudness, range, peak
  audio_tools.py extract movie.mkv --track 0:a:1 -o commentary.m4a      the second audio track as a file
  audio_tools.py extract movie.mkv --start 10:00 --end 10:30 -o passage.flac
  audio_tools.py extract movie.mkv -o speech.wav --rate 16000 --mono    for programs that recognise speech
  audio_tools.py normalize lecture.mp4 -o louder.mp4 --to -16           the film, every track at −16 LUFS
  audio_tools.py normalize interview.wav -o interview.m4a --to -16      a sound file

Output: `loudness` prints a table; `extract` writes .wav, .flac or .m4a; `normalize` writes a sound file or,
when the name ends like that of the film, the whole film with picture and subtitles copied unchanged.

How it works: loudness follows the EBU R128 standard and is given in LUFS. The scale ends at 0 and quiet
passages do not count; European television broadcasts at −23, podcasts and streaming services use −14 to −19.
The range (LU) says how far quiet and loud passages are apart. Peaks above 0 dB are distorted by many players.
A sound file always begins at the beginning of the film: a track that starts later gets silence in front, so
times measured in the file are valid for the film. AAC goes into .m4a without any loss when this allows it.
`normalize` changes the volume of the whole track by one value, so the balance inside it stays as it was; only
peaks that would exceed --peak are softened by a limiter. The first pass measures, the second one writes.
"""
from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from common.system import rerun_with

rerun_with("numpy", how_to_install="Install it with: python3 -m pip install numpy")

from common.media import duration, parse_time, probe, streams                   # noqa: E402
from common.packaging import mkv_arguments                                      # noqa: E402
from common.results import (check_target, end_like_ctrl_c, put_in_place, run_ffmpeg,        # noqa: E402
                            unfinished_name)
from common.system import Progress, fail, setup_console                         # noqa: E402
from measuring.sound import SILENT, audio_track, loudness, track_label          # noqa: E402
from measuring.timing import track_start                                        # noqa: E402

QUALITY = {                                     # how each kind of sound file is written
    ".wav": ["-c:a", "pcm_s16le"],
    ".flac": ["-c:a", "flac"],
    ".m4a": ["-c:a", "aac", "-b:a", "192k"],
}
COPIED_INTO_M4A = ("aac", "alac")
LOSSLESS = ("flac", "alac", "truehd", "mlp")    # and every pcm_…
AAC_PER_CHANNEL = 96                            # kbit/s; a second generation is then hard to notice
FROM_THE_START = "aresample=async=1:first_pts=0"        # silence in front of a track that begins later
SAME_START = 0.02                               # seconds; less than one frame of the picture
CLOSE_ENOUGH = 0.1                              # LU; smaller differences cannot be heard
CODEC_MARGIN = 0.4                              # dB; compression raises the peaks by a few tenths
MOST_TRIALS = 3                                 # measurements that look for the gain when the limiter works


# ---------------------------------------------------------------- loudness

def print_loudness(path: str | Path) -> None:
    tracks = streams(path, "audio")
    if not tracks:
        fail(f"No sound in the file: {path}")
    print(f"{path}\n  {'track':<8}{'loudness':>12}{'range':>10}{'peak':>11}   language, title")
    for i, track in enumerate(tracks):
        level = loudness(path, f"0:a:{i}")
        average = "silent" if level.average <= SILENT else f"{level.average:.1f} LUFS"
        print(f"  0:a:{i:<4}{average:>12}{level.range:>7.1f} LU{level.peak:>+8.1f} dB   {track_label(track)}",
              flush=True)


def command_loudness(args: argparse.Namespace) -> None:
    for path in args.files:
        print_loudness(path)


# ---------------------------------------------------------------- writing files

def write_media(arguments: list, output: Path, seconds: float, label: str) -> None:
    """Let ffmpeg write next to the target and put the file in its place only when it is complete."""
    unfinished = unfinished_name(output)
    try:
        run_ffmpeg([*arguments, unfinished], Progress(label, seconds), counts="seconds")
        put_in_place(unfinished, output)
    finally:
        unfinished.unlink(missing_ok=True)


def command_extract(args: argparse.Namespace) -> None:
    track, ending = audio_track(args.file, args.track), args.output.suffix.lower()
    start = parse_time(args.start) if args.start else 0.0
    end = min(parse_time(args.end), duration(args.file)) if args.end else duration(args.file)
    if not 0 <= start < end:
        fail("--start and --end: expected two times within the film, the first one earlier", 2)
    changed = args.start or args.end or args.rate or args.mono
    file_start = float(probe(args.file)["format"].get("start_time") or 0)
    starts_late = track_start(args.file, track) - file_start > SAME_START
    if ending == ".m4a" and track["codec_name"] in COPIED_INTO_M4A and not changed and not starts_late:
        source, settings, how = ["-i", args.file], ["-c:a", "copy"], "copied without any loss"
    else:
        source = [*(["-ss", start] if start else []), "-t", end - start, "-i", args.file]
        settings = ["-af", FROM_THE_START, *QUALITY[ending],
                    *(["-ar", args.rate] if args.rate else []), *(["-ac", 1] if args.mono else [])]
        how = f"{end - start:.3f} s"
    write_media([*source, "-map", args.track, "-vn", *settings], args.output, end - start, "extracting")
    print(f"{args.output}: {args.track} {track_label(track)}".rstrip() + f" ({how})")


# ---------------------------------------------------------------- the same loudness everywhere

def volume(gain: float, ceiling: float | None = None) -> str:
    """Filters that change the volume by `gain` dB and, if a ceiling is given, soften the peaks above it.

    Numbers with a decimal point come first: only they can hold a peak above 0 dB until the limiter works."""
    filters = f"aformat=sample_fmts=fltp,volume={gain:.2f}dB"
    if ceiling is not None:
        highest = 10 ** ((ceiling - CODEC_MARGIN) / 20)
        filters += f",alimiter=limit={highest:.4f}:attack=5:release=50:level=disabled:latency=1"
    return filters


def filters_for(path: str, track: str, target: float, ceiling: float) -> str:
    """What to do with a track to bring it to the target; empty when it is silent or already there."""
    before = loudness(path, track)
    gain = target - before.average
    if before.average <= SILENT or abs(gain) < CLOSE_ENOUGH:
        reason = "silent" if before.average <= SILENT else "already at this level"
        print(f"  {track}: {reason}, left as it is", flush=True)
        return ""
    if before.peak + gain <= ceiling:
        print(f"  {track}: {before.average:.1f} LUFS, changed by {gain:+.1f} dB", flush=True)
        return volume(gain)
    for _ in range(MOST_TRIALS):                # softened peaks lower the average a little, so raise it again
        missing = target - loudness(path, track, volume(gain, ceiling)).average
        gain += missing
        if missing < CLOSE_ENOUGH:
            break
    print(f"  {track}: {before.average:.1f} LUFS, changed by {gain:+.1f} dB, peaks softened", flush=True)
    return volume(gain, ceiling)


def codec_for(track: dict, place: str) -> list[str]:
    """In a film a lossless track stays lossless, any other becomes AAC."""
    if track["codec_name"] in LOSSLESS or track["codec_name"].startswith("pcm_"):
        return [f"-c:{place}", "flac"]
    return [f"-c:{place}", "aac", f"-b:{place}", f"{AAC_PER_CHANNEL * int(track.get('channels', 2))}k"]


def attachments(path: str, folder: Path) -> list:
    """ffmpeg arguments for fonts and the cover of an MKV: ffmpeg shows the cover as a second picture track
    and cannot write it back as such."""
    pictures = [stream["index"] for stream in probe(path)["streams"]
                if stream.get("disposition", {}).get("attached_pic")]
    without = [argument for index in pictures for argument in ("-map", f"-0:{index}")]
    return [*without, "-map", "-0:t?", *mkv_arguments(Path(path), [], folder)]


def normalize_film(args: argparse.Namespace, folder: Path) -> list:
    """ffmpeg arguments for a film: everything is copied except the tracks that need another volume."""
    tracks = [args.track] if args.track else [f"0:a:{i}" for i in range(len(streams(args.file, "audio")))]
    arguments = ["-map", "0", "-map", "-0:d?", "-c", "copy"]        # data tracks of cameras cannot be copied
    for track in tracks:
        filters, place = filters_for(args.file, track, args.to, args.peak), track.removeprefix("0:")
        if filters:
            arguments += [f"-filter:{place}", filters, *codec_for(audio_track(args.file, track), place)]
    if args.output.suffix.lower() == ".mkv":
        return arguments + attachments(args.file, folder)
    for_web = ["-movflags", "+faststart"] if args.output.suffix.lower() in (".mp4", ".m4v", ".mov") else []
    return arguments + for_web


def normalize_sound(args: argparse.Namespace) -> list[str]:
    """ffmpeg arguments for a sound file with one track."""
    track, quality = args.track or "0:a:0", QUALITY[args.output.suffix.lower()]
    filters = filters_for(args.file, track, args.to, args.peak)
    return ["-map", track, "-vn", "-af", f"{FROM_THE_START},{filters}".rstrip(","), *quality]


def command_normalize(args: argparse.Namespace) -> None:
    audio_track(args.file, args.track or "0:a:0")           # stops with a message if there is no such track
    film_ending, ending = Path(args.file).suffix.lower(), args.output.suffix.lower()
    if ending not in (film_ending, *QUALITY):
        fail(f"The name of the result must end with {', '.join(QUALITY)}, or with {film_ending} like the "
             f"film: the other tracks are copied, and another kind of file might not take them", 2)
    print(f"{args.file}: to {args.to:g} LUFS, peaks at most {args.peak:g} dB", flush=True)
    with tempfile.TemporaryDirectory(prefix="audio_tools_") as folder:
        settings = normalize_sound(args) if ending in QUALITY else normalize_film(args, Path(folder))
        write_media(["-i", args.file, *settings], args.output, duration(args.file), "writing")
    print_loudness(args.output)


# ---------------------------------------------------------------- the program

def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True, metavar="loudness | extract | normalize")

    measure = commands.add_parser("loudness", help="loudness, range and peak of every track")
    measure.add_argument("files", nargs="+", metavar="FILE")
    measure.set_defaults(run=command_loudness)

    extract = commands.add_parser("extract", help="one track as a separate file")
    extract.add_argument("file", metavar="FILE")
    extract.add_argument("--track", default="0:a:0", help="0:a:0 = the first audio track (default)")
    extract.add_argument("--start", help="beginning of the wanted part (default: of the film)")
    extract.add_argument("--end", help="end of the wanted part (default: of the film)")
    extract.add_argument("--rate", type=int, help="samples per second, e.g. 16000 (default: as in the film)")
    extract.add_argument("--mono", action="store_true", help="mix all channels into one")
    extract.set_defaults(run=command_extract)

    normalize = commands.add_parser("normalize", help="bring the loudness to a given level")
    normalize.add_argument("file", metavar="FILE")
    normalize.add_argument("--to", type=float, default=-16.0, help="wanted loudness in LUFS (default -16)")
    normalize.add_argument("--peak", type=float, default=-1.0, help="highest allowed peak in dB (default -1)")
    normalize.add_argument("--track", help="only this track (default: all in a film, 0:a:0 for a sound file)")
    normalize.set_defaults(run=command_normalize)

    for command in (extract, normalize):
        command.add_argument("-o", "--output", required=True, type=Path)
        command.add_argument("--overwrite", action="store_true", help="replace an existing result")
    args = parser.parse_args()
    if args.command == "extract" and args.output.suffix.lower() not in QUALITY:
        parser.error(f"the name of the result must end with {', '.join(QUALITY)}")
    if args.command == "normalize" and not (-70 < args.to < 0 and -24 <= args.peak <= 0):
        parser.error("--to must lie between -70 and 0, --peak between -24 and 0")
    return args


def main() -> int:
    args = parse_arguments()
    if args.command != "loudness":
        probe(args.file)                        # stops with a message if there is no such file
        check_target(args.output, [Path(args.file)], args.overwrite)
    args.run(args)
    return 0


if __name__ == "__main__":
    setup_console()
    end_like_ctrl_c()
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        fail("\nInterrupted; no half-written file is left.")
