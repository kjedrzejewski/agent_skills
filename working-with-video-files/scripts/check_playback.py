#!/usr/bin/env python3
"""check_playback.py -- plays parts of a film in VLC, without a window: do sound and subtitles really come?

Usage:
  check_playback.py movie.mkv                                  a few telling places, about a minute
  check_playback.py movie.mkv --at 4:07 --at 1:02:30           these places
  check_playback.py movie.mkv --seconds 30 --sound 2 --subtitles 3      other tracks; 1 is the first one
  check_playback.py movie.mkv --sheet played.jpg               also pictures of what was shown

Output: a line for each place: whether the sound was heard, and how many of the subtitles that begin there have
appeared; everything missing is named with its time. Exit code 1 = something is missing, or the computer was too
busy for a fair trial.

How it works: VLC plays the film at normal speed, as for a viewer, and starts with the tracks that are on by
default. Its sound is compared with the sound of the track, its pictures with the same pictures of the film: what
differs has been drawn by the player. A text counts as shown when something new is drawn at the moment it should
begin. Without --at the program takes the place of the longest subtitle, because others that begin under it get
lost most easily, then the beginning, the middle and the end. Do not run heavy programs at the same time: a
player that cannot keep up waits longer for late subtitles and hides the fault.
"""
from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from common.system import rerun_with

rerun_with("PIL", how_to_install="Install it with: python3 -m pip install numpy pillow")

import numpy as np                                                              # noqa: E402

from common.interleaving import contents_of                                      # noqa: E402
from common.media import clock, duration, parse_time, streams                   # noqa: E402
from common.requirements import vlc                                             # noqa: E402
from common.subtitles import Subtitle, plain_text, read_subtitles               # noqa: E402
from common.system import fail, setup_console                                   # noqa: E402
from common.tracks import BITMAP_SUBTITLES, as_file                             # noqa: E402
from measuring.playback import Overlay, Played, play, silences                  # noqa: E402

SECONDS = 15.0              # length of one place
RUN_UP = 3.0                # s played before the first text that matters
LONG = 8.0                  # s; under a subtitle that stays longer others may begin
EDGE = 0.7                  # s at the end of a stretch in which no text is judged
AGAIN = 0.15                # s; the same text again after a shorter gap does not change the picture
PICTURES = 12               # on the sheet, for one place


def default_track(film: Path, kind: str) -> int | None:
    """The track a player takes by itself: the one marked as default; for sound, without a mark, the first."""
    tracks = streams(film, kind)
    marked = [number for number, stream in enumerate(tracks) if stream["disposition"]["default"]]
    return marked[0] if marked else 0 if tracks and kind == "audio" else None


def texts_of(film: Path, track: int | None, folder: Path) -> list[Subtitle]:
    """The subtitles of a track; none if there is no track or if it consists of pictures."""
    if track is None:
        return []
    if streams(film, "subtitle")[track]["codec_name"] in BITMAP_SUBTITLES:
        print("These subtitles are pictures, so only the sound is judged.")
        return []
    found = read_subtitles(as_file(film, f"0:s:{track}", folder), may_be_empty=True)
    return [text for text in found if plain_text(text.text).strip()]


def telling_places(texts: list[Subtitle], length: float, seconds: float) -> list[float]:
    """Beginnings of the stretches to play."""
    first, last = (texts[0].start, texts[-1].start) if texts else (0.0, length)
    middle = min((text.start for text in texts), key=lambda start: abs(start - length / 2), default=length / 2)
    longest = max(texts, key=lambda text: text.end - text.start, default=None)
    wanted = [longest.start] if longest and longest.end - longest.start > LONG else []
    places: list[float] = []
    for moment in [*wanted, first, middle, last - seconds / 2]:
        place = min(max(0.0, moment - RUN_UP), max(0.0, length - seconds))
        if all(abs(place - other) >= seconds for other in places):
            places.append(place)
    return places


def beginnings(texts: list[Subtitle], start: float, end: float) -> list[Subtitle]:
    """Texts that should appear in this stretch, one for every moment."""
    found: list[Subtitle] = []
    for number, text in enumerate(texts):
        same = [before for before in texts[max(0, number - 3):number]
                if before.text == text.text and -AGAIN < text.start - before.end < AGAIN]
        if start + 1 <= text.start <= end - EDGE and not same and (
                not found or text.start - found[-1].start > AGAIN):
            found.append(text)
    return found


def judge(film: Path, played: Played, start: float, sound: int | None, texts: list[Subtitle]) -> tuple[bool, str]:
    """(whether everything came, a report)."""
    if not played.kept_up:
        return False, "The player could not keep up, so this proves nothing. Close other programs and repeat it."
    problems, remarks = [], []
    if sound is None:
        remarks.append("no sound track")
    elif lost := silences(played, film, sound, start):
        problems += [f"NO SOUND from {clock(begin, 1)} to {clock(end, 1)}" for begin, end in lost]
    else:
        remarks.append("sound as in the file")
    expected = beginnings(texts, start, start + played.seconds)
    if expected:
        overlay = Overlay(played, film, start)
        seen = [(text, overlay.appeared_at(text.start, text.end)) for text in expected]
        remarks.append(f"{sum(shown is True for _, shown in seen)} of {len(seen)} subtitles appeared")
        problems += [f"NOT SHOWN at {clock(text.start, 1)}: {' / '.join(plain_text(text.text).split(chr(10)))[:70]}"
                     for text, shown in seen if shown is False]
        if unclear := [clock(text.start, 1) for text, shown in seen if shown is None]:
            remarks.append(f"could not be judged: {', '.join(unclear)}")
    else:
        remarks.append("no subtitle begins here")
    return not problems, "; ".join(remarks) + "".join(f"\n      {problem}" for problem in problems)


def draw_sheet(path: Path, stretches: list[tuple[float, Played]]) -> None:
    """Pictures of what was shown, evenly spread, one row for each place."""
    from PIL import Image
    rows = []
    for _, played in stretches:
        chosen = np.linspace(0, len(played.pictures) - 1, PICTURES).astype(int)
        halves = np.array_split(played.pictures[chosen], 2)
        rows += [np.concatenate(list(half), axis=1) for half in halves]
    Image.fromarray(np.concatenate(rows).astype(np.uint8)).save(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("movie", type=Path)
    parser.add_argument("--at", type=parse_time, action="append", default=[], metavar="TIME",
                        help="play from here, e.g. 4:07; may be repeated")
    parser.add_argument("--seconds", type=float, default=SECONDS, help="how much of each place (default 15)")
    parser.add_argument("--sound", type=int, metavar="N", help="sound track to play (default: as in the player)")
    parser.add_argument("--subtitles", type=int, metavar="N", help="subtitle track (default: as in the player)")
    parser.add_argument("--sheet", type=Path, metavar="FILE", help="save pictures of what was shown")
    options = parser.parse_args()
    film = options.movie.expanduser()
    if not vlc():
        fail("VLC is missing. scripts/check_setup.py says how to install it.")
    chosen = []
    for kind, number in (("audio", options.sound), ("subtitle", options.subtitles)):
        if number is not None and not 1 <= number <= len(streams(film, kind)):
            fail(f"{film.name} has {len(streams(film, kind))} {kind} tracks, so there is no number {number}", 2)
        chosen.append(number - 1 if number else None)
    sound, subtitles = (default_track(film, kind) if number is None else number
                        for kind, number in zip(("audio", "subtitle"), chosen))
    length = duration(film) or contents_of(film).length         # some files do not say how long they are
    if options.at and max(options.at) > length - 1:
        fail(f"{film.name} lasts {clock(length, 1)}, so nothing can be played from {clock(max(options.at), 1)}", 2)
    all_right, stretches = True, []
    with tempfile.TemporaryDirectory(prefix="playback-") as folder:
        texts = texts_of(film, subtitles, Path(folder))
    names = [f"{word} {number + 1 if number is not None else 'none'}"
             for word, number in (("sound", sound), ("subtitles", subtitles))]
    print(f"{film.name}: {', '.join(names)}", flush=True)
    for start in options.at or telling_places(texts, length, options.seconds):
        played = play(film, start, min(options.seconds, length - start), *chosen)
        right, report = judge(film, played, start, sound, texts)
        print(f"  {clock(start, 1)}  {report}", flush=True)
        all_right &= right
        stretches.append((start, played))
    if options.sheet:
        draw_sheet(options.sheet, stretches)
        print(f"Pictures: {options.sheet}")
    return 0 if all_right else 1


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
