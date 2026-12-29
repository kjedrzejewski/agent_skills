#!/usr/bin/env python3
"""find_boundaries.py -- where shots, black passages, silences and repeated scenes begin and end.

Usage:
  find_boundaries.py cuts movie.mkv 0:40-1:10 22:05-22:30     hard cuts and black passages in two stretches
  find_boundaries.py cuts movie.mkv                           the same in the whole film
  find_boundaries.py silence movie.mkv 0:40-1:10              passages without sound; a good place to cut
  find_boundaries.py loudness movie.mkv 21:50-22:10           level every 0.2 s: where does music fade out?
  find_boundaries.py repeats part1.mkv part2.mkv --tail 150   is the end of part 1 shown again in part 2?

Output: times on the screen, on the same clock as in a player, exact to the frame for the picture.
  cut      time of the first frame of the new shot; in brackets the mean change of brightness (0–255)
  black    from its first frame to the first frame that is no longer black
  repeats  the same passage in both films
Measuring all frames of a film takes a while. The measurements stay in the cache folder of the system, so an
interrupted search goes on where it stopped, and the next one in the same film is immediate.

How it works: a cut is a sudden change of brightness, much larger than the motion around it. When whole areas
become brighter or darker while the outlines stay the same, only the light has changed: a flash, a siren, a
lamp switched on; this does not count. A slow transition (a dissolve, a fade) has no single frame at which it
happens, so it is not listed; a fade to black shows up as a black passage. The top and bottom 15% of the
picture are left out, because subtitles and black bars are there.
Without --below, silence is what is hardly louder than the quietest moments of this very sound.
`repeats` looks for the last --tail seconds of the first film in the whole second one, and for the first
--tail seconds of the second film in the whole first one. It compares the distribution of light and dark, so
another quality or brightness does not matter.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor

from common.system import rerun_with

rerun_with("numpy", how_to_install="Install it with: python3 -m pip install numpy")

from common.media import clock, duration, parse_time, video_info                # noqa: E402
from common.system import fail, setup_console                                   # noqa: E402
from measuring.pictures import decoders                                         # noqa: E402
from measuring.repeats import look, repeated_runs                               # noqa: E402
from measuring.shots import Measured, find_black, find_cuts, measure, measure_film, runs    # noqa: E402
from measuring.sound import audio_track, levels, silence_limit                  # noqa: E402

MARGIN = 1.0                        # seconds measured on both sides of a stretch, to judge its edges
STEP = 0.01                         # seconds; how often the level is measured when looking for silence…
AVERAGED = 5                        # …and over how many measurements it is averaged


def parse_window(text: str | None, length: float) -> tuple[float, float]:
    """"0:40-1:10" -> (40.0, 70.0). "22:05-" and "22:05-end" last until the end, "-1:10" from the start."""
    first, dash, last = (text or "-").replace("–", "-").partition("-")
    start = parse_time(first) if first.strip() else 0.0
    end = min(parse_time(last), length) if last.strip().lower() not in ("", "end") else length
    if not dash or not 0 <= start < end:
        fail(f"\"{text}\": expected FROM-TO within {clock(length, 1)}, for example 0:40-1:10", 2)
    return start, end


# ---------------------------------------------------------------- cuts and black

def describe_events(measured: Measured, fps: float, start: float, end: float) -> list[str]:
    """One line for every cut and black passage between `start` and `end`, in order of time."""
    cuts, times = set(find_cuts(measured, fps).tolist()), measured.times
    lines = []
    for first, after in find_black(measured):
        remarks = [f"{after - first} frames"]
        if first > 0:                           # else it began before the measured part, or with the film
            remarks.append(f"begins with a {'cut' if first in cuts else 'fade'}")
        if after < len(times):
            remarks.append(f"ends with a {'cut' if after in cuts else 'fade'}")
        until = times[after] if after < len(times) else end
        if times[first] < end and until > start:
            lines.append((times[first], f"black until {clock(until, 3)} ({', '.join(remarks)})"))
        cuts -= set(range(first, after + 1))    # changes of a picture that stays black are none
    lines += [(times[i], f"cut ({measured.change[i]:.0f})") for i in cuts if start <= times[i] < end]
    return [f"  {clock(time, 3):>12}  {text}" for time, text in sorted(lines)]


def command_cuts(args: argparse.Namespace) -> None:
    length, fps = duration(args.file), float(video_info(args.file).fps)
    if not args.windows:
        lines = describe_events(measure_film(args.file), fps, 0, length)
        black = sum("  black until" in line for line in lines)
        print(f"{args.file}, whole film: {len(lines) - black} cuts, {black} black passages")
        print("\n".join(lines))
        return
    windows = [parse_window(text, length) for text in args.windows]

    def measure_around(window: tuple[float, float]) -> Measured:
        return measure(args.file, max(0, window[0] - MARGIN), min(window[1] + MARGIN, length))
    with ThreadPoolExecutor(decoders(args.file)) as pool:
        for (start, end), measured in zip(windows, pool.map(measure_around, windows)):
            print(f"{clock(start, 3)} – {clock(end, 3)}")
            lines = describe_events(measured, fps, start, end)
            print("\n".join(lines) or "  no cut and no black passage", flush=True)


# ---------------------------------------------------------------- sound

def command_silence(args: argparse.Namespace) -> None:
    audio_track(args.file, args.track)                      # stops with a message if there is no such track
    length = duration(args.file)
    for start, end in [parse_window(text, length) for text in args.windows] or [(0.0, length)]:
        level = levels(args.file, args.track, start, end, STEP, AVERAGED)
        limit = silence_limit(level) if args.below is None else args.below
        found = [(a, b) for a, b in runs(level < limit) if (b - a) * STEP >= args.shortest]
        print(f"{clock(start, 3)} – {clock(end, 3)}: below {limit:.0f} dB for {args.shortest:g} s or more")
        for a, b in found:
            begins, ends = clock(start + a * STEP, 2), clock(start + b * STEP, 2)
            print(f"  {begins:>11} – {ends:<11} {(b - a) * STEP:6.2f} s")
        if not found:
            print("  nowhere; try a higher --below or a lower --shortest")


def command_loudness(args: argparse.Namespace) -> None:
    audio_track(args.file, args.track)
    start, end = parse_window(args.window, duration(args.file))
    level = levels(args.file, args.track, start, end, args.step)
    print(f"{args.file} {args.track}: level in dB every {args.step:g} s; rows begin at the time on the left")
    for i in range(0, len(level), 10):
        values = " ".join(f"{value:4.0f}" for value in level[i:i + 10])
        print(f"  {clock(start + i * args.step, 2):>11}  {values}")


# ---------------------------------------------------------------- repeated scenes

def join_overlapping(passages: list[tuple[float, float, float]], step: float) -> list[list[float]]:
    """[start in A, start in B, length]: a passage longer than --tail is found in two parts that overlap."""
    joined: list[list[float]] = []
    for time_a, time_b, length in sorted(passages):
        last = next((p for p in joined if abs((p[1] - p[0]) - (time_b - time_a)) < step / 2
                     and time_a <= p[0] + p[2] + step), None)
        if last:
            last[2] = max(last[2], time_a + length - last[0])
        else:
            joined.append([time_a, time_b, length])
    return joined


def command_repeats(args: argparse.Namespace) -> None:
    a0, a1 = parse_window(args.a, duration(args.first))
    b0, b1 = parse_window(args.b, duration(args.second))
    step = float(1 / video_info(args.first).fps)
    first, second = look(args.first, step).between(a0, a1), look(args.second, step).between(b0, b1)
    ending, beginning = first.between(a1 - args.tail, a1), second.between(b0, b0 + args.tail)
    passages = [(ending.times[run.strip], second.times[run.film], run.count * step)
                for run in repeated_runs(ending, second, step)]
    passages += [(first.times[run.film], beginning.times[run.strip], run.count * step)
                 for run in repeated_runs(beginning, first, step)]
    print(f"A = {args.first}\nB = {args.second}\n"
          f"{clock(max(a0, a1 - args.tail))}–{clock(a1)} of A looked for in B, "
          f"{clock(b0)}–{clock(min(b1, b0 + args.tail))} of B in A:")
    for time_a, time_b, length in join_overlapping(passages, step):
        print(f"  A {clock(time_a, 3)} – {clock(time_a + length, 3)}  =  B {clock(time_b, 3)} – "
              f"{clock(time_b + length, 3)}   ({length:.2f} s)")
    if not passages:
        print("  nothing is repeated")


# ---------------------------------------------------------------- the program

def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True,
                                     metavar="cuts | silence | loudness | repeats")
    window_help = "stretches of the film, for example 0:40-1:10 or 22:05-end (default: the whole film)"

    cuts = commands.add_parser("cuts", help="hard cuts and black passages, exact to the frame")
    cuts.add_argument("file", metavar="FILE")
    cuts.add_argument("windows", nargs="*", metavar="FROM-TO", help=window_help)
    cuts.set_defaults(run=command_cuts)

    silence = commands.add_parser("silence", help="passages without sound")
    silence.add_argument("file", metavar="FILE")
    silence.add_argument("windows", nargs="*", metavar="FROM-TO", help=window_help)
    silence.add_argument("--below", type=float, metavar="DB",
                         help="level under which it is silent, e.g. -45 (default: chosen for this sound)")
    silence.add_argument("--shortest", type=float, default=0.3, help="shortest silence in s (default 0.3)")
    silence.set_defaults(run=command_silence)

    loud = commands.add_parser("loudness", help="level of the sound at short intervals")
    loud.add_argument("file", metavar="FILE")
    loud.add_argument("window", metavar="FROM-TO")
    loud.add_argument("--step", type=float, default=0.2, help="interval in seconds (default 0.2)")
    loud.set_defaults(run=command_loudness)
    for command in (silence, loud):
        command.add_argument("--track", default="0:a:0", help="audio track, 0:a:0 = the first one (default)")

    repeats = commands.add_parser("repeats", help="the end of A and the start of B in the other film")
    repeats.add_argument("first", metavar="A")
    repeats.add_argument("second", metavar="B")
    repeats.add_argument("--tail", type=float, default=150.0, help="seconds from each film (default 150)")
    repeats.add_argument("--a", metavar="FROM-TO", help="the part of A that matters, e.g. without credits")
    repeats.add_argument("--b", metavar="FROM-TO", help="the part of B that matters")
    repeats.set_defaults(run=command_repeats)
    args = parser.parse_args()
    if args.command == "loudness" and args.step < STEP or args.command == "silence" and args.shortest < STEP:
        parser.error(f"the shortest interval is {STEP} s")
    return args


def main() -> int:
    args = parse_arguments()
    args.run(args)
    return 0


if __name__ == "__main__":
    setup_console()
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        fail("\nInterrupted; the same command goes on from here.")
