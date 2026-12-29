#!/usr/bin/env python3
"""compare_releases.py -- how two releases of the same film fit together; is the picture of a file scrambled?

Usage:
  compare_releases.py mine.mkv theirs.mkv                    which part of one is where in the other
  compare_releases.py mine.mkv theirs.mkv --track-b 0:a:1    compare with another audio track of the second
  compare_releases.py mine.mkv silent.mp4 --by picture       when the sound has nothing in common; slower
  compare_releases.py mine.mkv theirs.mkv --json             the same for another program
  compare_releases.py scrambled download.mp4                 is the picture cut into pieces in a wrong order?

Output: a table "A from–to = B from–to" with the offset (seconds to add to a time in A to get the time in B),
the passages that only one of the files has, the speed when it differs (25 against 23.976 frames per second),
the agreement of the picture in several places, and the commands that move subtitles from one release to the
other. Exit code 1 = the files have nothing in common, or the picture is scrambled.

How it works: 50 times a second the sound is described by the level of 12 frequency bands, compared with the
second around it. This pattern survives another codec, volume and speed. Pieces of B are looked for in A; the
shifts found this way are then followed through the whole film, which shows where the two run together and
where one of them goes its own way. In films dubbed into another language the music and the effects are
usually the same, and that is enough. Finally every shift is measured to a millisecond, and pictures from both
files are compared.
`scrambled`: some copies on the internet have the picture cut into equal pieces in a changed order, while the
sound is untouched, to get past automatic recognition. Then hard cuts come at perfectly regular times, and the
picture at the end of a piece goes on in another piece instead of the next one. The first 15 minutes are
examined.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path

from common.system import rerun_with

rerun_with("numpy", how_to_install="Install it with: python3 -m pip install numpy")

from common.media import clock, streams                                         # noqa: E402
from common.system import command_line, fail, setup_console                                   # noqa: E402
from measuring.agreement import Place, check_picture, correct_shifts, sort_places       # noqa: E402
from measuring.alignment import Comparison, compare, speed_name                 # noqa: E402
from measuring.passages import SAME_SHIFT                                       # noqa: E402
from measuring.scrambling import FEWEST_CUTS, find_scrambling, reversed_block   # noqa: E402
from measuring.sound import audio_track, language_name, track_label             # noqa: E402

WORTH_REMOVING = 0.5                # seconds; subtitles of a missing part at least this long are removed
UNNOTICED_LAG = 0.05                # seconds between picture and sound
SUBTITLE_FILES = Path(__file__).parents[2] / "subtitles-in-a-new-language" / "scripts" / "subtitle_files.py"


# ---------------------------------------------------------------- commands for subtitles

def shift_command(source: str, target: str, times: str, steps: list[tuple[float, float]],
                  missing: list[tuple[float, float]]) -> str:
    """The command that moves subtitles from one release to the other.

    `steps` = (from this time on, seconds to add), `missing` = parts that the other release does not have, whose
    subtitles are left out."""
    moves = [(since, "0" if abs(seconds) < 0.0005 else f"{seconds:.3f}".replace(".000", ""))
             for since, seconds in steps]
    moves += [(start, "out") for start, end in missing if end - start > WORTH_REMOVING]
    parts = ["--times", times] if times != "1" else []
    for number, (since, by) in enumerate(sorted(moves)):
        parts += ["--by", by] if number == 0 else ["--from", f"{since:.2f}", "--by", by]
    return command_line(SUBTITLE_FILES, "shift", f"{source}.srt", "-o", f"{target}.srt", *parts)


def shift_commands(a: str, b: str, result: Comparison) -> dict[str, str]:
    """Commands for subtitles made for A and for subtitles made for B."""
    name_a, name_b = Path(a).stem, Path(b).stem
    top, slash, bottom = speed_name(result.speed).partition("/")
    inverse = f"{bottom}/{top}" if slash else "1" if result.speed == 1 else f"{1 / result.speed:.6f}"
    from_a = [(p.start, -p.shift / result.speed) for p in result.passages]
    from_b = [(result.in_b(p.start, p), p.shift) for p in result.passages]
    return {"a_to_b": shift_command(name_a, f"{name_a}.for_{name_b}", inverse, from_a, result.only_in_a()),
            "b_to_a": shift_command(name_b, f"{name_b}.for_{name_a}", speed_name(result.speed), from_b,
                                    result.only_in_b())}


# ---------------------------------------------------------------- the report

def as_data(a: str, b: str, tracks: tuple[str, str] | None, result: Comparison, places: list[Place]) -> dict:
    """Everything for --json."""
    same, _, _, lag = sort_places(places)
    return {
        "a": a, "b": b, "tracks": tracks, "speed": speed_name(result.speed),
        "times": round(1 / result.speed, 7),
        "matches": [{"a": [round(p.start, 3), round(p.end, 3)],
                     "b": [round(result.in_b(p.start, p), 3), round(result.in_b(p.end, p), 3)],
                     "offset": round(-p.shift / result.speed, 3),
                     "other_sound": [[round(start, 2), round(end, 2)] for start, end in p.different]}
                    for p in result.passages],
        "only_in_a": [[round(start, 2), round(end, 2)] for start, end in result.only_in_a()],
        "only_in_b": [[round(start, 2), round(end, 2)] for start, end in result.only_in_b()],
        "picture": {"checked": len(places), "agree": len(same), "lag": lag,
                    "places": [{"a": round(p.time_a, 2), "b": round(p.time_b, 2),
                                "likeness": round(p.likeness, 3), "lag": round(p.lag, 2)} for p in places]},
        "shift_commands": shift_commands(a, b, result)}


def table(result: Comparison) -> list[str]:
    """Rows in the order of A; what only B has stands before the passage that follows it in B."""
    rows = []
    for p in result.passages:
        times = [clock(time, 2) for time in (p.start, p.end, result.in_b(p.start, p), result.in_b(p.end, p))]
        offset = round(-p.shift / result.speed, 3) + 0.0                # + 0.0: no "-0.000"
        rows.append((p.start, "A {} – {}  =  B {} – {}".format(*times) + f"   offset {offset:+.3f} s"))
    for start, end in result.only_in_a():
        rows.append((start, f"A {clock(start, 2)} – {clock(end, 2)}  only in A ({end - start:.2f} s)"))
    for start, end in result.only_in_b():
        following = [p.start for p in result.passages if result.in_b(p.start, p) >= end - SAME_SHIFT]
        place = min(following, default=result.length_a) - 0.001
        rows.append((place, f"B {clock(start, 2)} – {clock(end, 2)}  only in B ({end - start:.2f} s)"))
    return [text for _, text in sorted(rows)]


def print_result(a: str, b: str, tracks: tuple[str, str] | None, result: Comparison,
                 places: list[Place]) -> None:
    lengths = result.length_a, result.length_b
    for name, path, length, track in zip("AB", (a, b), lengths, tracks or ("", "")):
        sound = f", sound {track} {track_label(audio_track(path, track))}".rstrip() if track else ""
        print(f"{name} = {path} ({clock(length, 1)}{sound})")
    if result.speed != 1:
        print(f"Speed: B runs {'faster' if result.speed > 1 else 'slower'}, {speed_name(result.speed)}. "
              f"Time in B = time in A × {1 / result.speed:.6f} + offset")
    print("\n".join(f"  {row}" for row in table(result)))
    different = sorted(stretch for passage in result.passages for stretch in passage.different)
    if different:
        listed = ", ".join(f"{clock(start)}–{clock(end)}" for start, end in different[:5])
        seconds = sum(end - start for start, end in different)
        print(f"Sound: different in {len(different)} stretches of A ({seconds:.0f} s in all), while the time "
              f"goes on without a break.\n  Another language, or another version of a scene? "
              f"({listed}{', …' if different[5:] else ''})")
    if places:
        print_picture(a, b, places)
    if result.speed == 1 and len(result.passages) == 1 and abs(result.passages[0].shift) < UNNOTICED_LAG:
        print("Subtitles made for one of them fit the other one as they are")
        return
    commands = shift_commands(a, b, result)
    print(f"Subtitles made for A, to be used with B:\n  {commands['a_to_b']}\n"
          f"Subtitles made for B, to be used with A:\n  {commands['b_to_a']}\n"
          f"  (subtitle_files.py comes with the skill subtitles-in-a-new-language)")


def print_picture(a: str, b: str, places: list[Place]) -> None:
    same, moved, other, lag = sort_places(places)
    if len(moved) >= 3:
        lags = ", ".join(f"{place.lag:+.1f}" for place in places if place.recognised)
        print(f"Picture: out of order. In B the same pictures come at changing distances from the sound:\n"
              f"  {lags} s. Try `compare_releases.py scrambled` on both files")
        return
    in_step = f"but {abs(lag):.2f} s {'later' if lag > 0 else 'earlier'} than the sound"
    if abs(lag) < UNNOTICED_LAG:
        in_step = "in step with the sound"
    print(f"Picture: the same in {len(same)} of {len(places)} places{', ' + in_step if same else ''}")
    doubtful = moved + other
    if doubtful:
        times_a = " ".join(f"{place.time_a:.1f}" for place in doubtful)
        times_b = " ".join(f"{place.time_b:.1f}" for place in doubtful)
        print(f"  Different or hard to recognise in the others. To see them:\n"
              f"  contact_sheet.py \"{a}\" {times_a} -o a.png\n"
              f"  contact_sheet.py \"{b}\" {times_b} -o b.png")


# ---------------------------------------------------------------- the two jobs

def matching_tracks(a: str, b: str, wanted_a: str | None, wanted_b: str | None) -> tuple[str, str]:
    """The tracks to compare: the wanted ones, or the first pair in the same language, or the first ones."""
    for path in (a, b):
        if not streams(path, "audio"):
            fail(f"{path} has no sound; add --by picture")
    chosen = wanted_a or "0:a:0", wanted_b or "0:a:0"
    if not (wanted_a or wanted_b):
        languages = [[language_name(track.get("tags", {}).get("language", "und"))
                      for track in streams(path, "audio")] for path in (a, b)]
        common = [name for name in languages[0] if name and name in languages[1]]
        if common:
            chosen = tuple(f"0:a:{names.index(common[0])}" for names in languages)
    audio_track(a, chosen[0])                               # stops with a message if there is no such track
    audio_track(b, chosen[1])
    return chosen


def command_compare(args: argparse.Namespace) -> int:
    a, b = args.files
    tracks = None if args.by == "picture" else matching_tracks(a, b, args.track_a, args.track_b)
    result = compare(a, b, tracks)
    if result is None:
        advice = "; if the picture is the same and only the sound is not, add --by picture" if tracks else ""
        fail(f"The {args.by} of {a} and {b} has nothing in common{advice}")
    places = check_picture(a, b, result) if streams(a, "video") and streams(b, "video") else []
    if not tracks:
        correct_shifts(result, places)
    if args.json:
        print(json.dumps(as_data(a, b, tracks, result, places), ensure_ascii=False, indent=1), file=args.out)
    else:
        print_result(a, b, tracks, result, places)
    return 0


def command_scrambled(args: argparse.Namespace) -> int:
    path = args.files[1]
    signs = find_scrambling(path)
    found = bool(signs and signs.found)
    if args.json:
        data = {"file": path, "scrambled": found}
        if signs:
            data |= {"piece": round(signs.piece, 4), "joints": signs.joints, "cuts_at_joints": signs.cuts,
                     "goes_on_elsewhere": signs.elsewhere, "steps": dict(signs.steps.most_common(6)),
                     "reversed_block": reversed_block(signs) if found else 0}
        print(json.dumps(data, ensure_ascii=False, indent=1), file=args.out)
    elif not signs:
        print(f"{path}: no sign of a scrambled picture (fewer than {FEWEST_CUTS} hard cuts)")
    elif not found:
        print(f"{path}: the picture is in its normal order.\n"
              f"  The most regular cuts, every {signs.piece:.2f} s, are at {signs.cuts} of {signs.joints} "
              f"possible places; the picture goes on elsewhere after {signs.elsewhere}")
    else:
        print(f"{path}: THE PICTURE IS SCRAMBLED.\n"
              f"  It is cut into pieces of {signs.piece:.2f} s, with a hard cut at {signs.cuts} of "
              f"{signs.joints} joints.\n"
              f"  After {signs.elsewhere} of them the picture goes on in another piece, not the next one:")
        for step, count in signs.steps.most_common(3):
            pieces = f"{abs(step)} piece{'' if abs(step) == 1 else 's'}"
            print(f"  {count:6} times {pieces} {'earlier' if step < 0 else 'later'}")
        block = reversed_block(signs)
        if block:
            print(f"  So blocks of {block} pieces ({block * signs.piece:.1f} s) are shown in reverse.")
        print("  The sound is usually untouched. If the picture is needed, look for another release")
    return 1 if found else 0


# ---------------------------------------------------------------- the program

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter,
                                     usage="compare_releases.py A B [options]\n"
                                           "       compare_releases.py scrambled FILE [--json]")
    parser.add_argument("files", nargs=2, metavar=("A", "B"),
                        help="two releases, or the word `scrambled` and a file")
    parser.add_argument("--by", choices=("sound", "picture"), default="sound",
                        help="what to compare (default: sound)")
    parser.add_argument("--track-a", metavar="0:a:N",
                        help="audio track of A (default: the first pair of tracks in the same language)")
    parser.add_argument("--track-b", metavar="0:a:N", help="audio track of B")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args()
    command = command_scrambled if args.files[0] == "scrambled" else command_compare
    if not args.json:
        return command(args)
    args.out = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):            # progress lines must not get into the JSON
        return command(args)


if __name__ == "__main__":
    setup_console()
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        fail("\nInterrupted.")
