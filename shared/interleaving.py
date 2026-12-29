"""interleaving.py -- sound and subtitles have to lie in a film next to the picture they belong to.

  contents_of(file)                  what the packets of a film or of a subtitle file say
  waiting(longest, size, seconds)    arguments that make ffmpeg put sound and subtitles in their places
  misplaced(film)                    tracks that a player would miss, one message for each

A player reads a film from the beginning and looks about a second ahead. What lies further behind comes too
late: the sound stays silent, the subtitle never appears. Nothing is missing from the file, so programs that
read the whole of it find no fault.

ffmpeg writes such files unasked. After a subtitle that stays for 40 seconds it reads the next one only when
the picture has come to the end of these 40 seconds, yet it holds the picture back for 10 seconds at most.
Whatever begins under the long subtitle then lies up to 30 seconds behind its picture. A sound track of the
film that ends early or has a hole does the same to everything that comes from other files.
"""
from __future__ import annotations

import functools
from dataclasses import dataclass
from pathlib import Path

from .media import clock, run, streams
from .system import memory_gb

TOO_LATE = 1.5                  # seconds behind the picture; players look a little more than one second ahead
USUAL_WAIT = 10.0               # seconds for which ffmpeg holds the picture back unasked
MEMORY_SHARE = 0.25             # of the free memory, for the part of the film that is held back
SHORT_PAUSE = 1.0               # seconds between two packets that do not matter
EMPTY = 2                       # bytes of an MP4 subtitle without text; it only ends the one before it


# ---------------------------------------------------------------- reading the packets

@dataclass(frozen=True)
class Contents:
    """What the packets of a file say."""
    frames: int                 # packets of the picture...
    length: float               # ...and seconds from the first of them to the last
    longest: float              # seconds for which the longest subtitle stays on the screen
    pause: float                # seconds without the picture or one of the sound tracks: before it begins,
                                # in a hole, after its end
    behind: dict[int, float]    # stream number -> seconds by which it lies behind the picture, at worst


def contents_of(file: Path) -> Contents:
    """Reads the file from beginning to end, but only once, however often it is asked."""
    return _contents(str(file), Path(file).stat().st_mtime)


@functools.lru_cache(maxsize=32)
def _contents(file: str, _modified: float) -> Contents:
    listing = run(["ffprobe", "-v", "error", "-show_entries",
                   "packet=codec_type,stream_index,pts_time,duration_time,size,pos", "-of", "csv=p=0", file])
    longest, count = 0.0, dict.fromkeys(_steady_tracks(file), 0)
    times: dict[int, list[tuple[float, float]]] = {number: [] for number in count}      # (start, end)
    places: list[tuple[int, int, float]] = []                                           # (place, stream, start)
    for line in listing.stdout.decode().splitlines():
        kind, stream, start, length, size, place = (line.split(",") + [""] * 5)[:6]
        number, lasts = int(stream), 0.0 if length in ("", "N/A") else float(length)
        if kind == "subtitle" and int(size) <= EMPTY:
            continue
        if kind == "subtitle":
            longest = max(longest, lasts)
        if number in count:
            count[number] += 1
        if start in ("", "N/A"):
            continue
        if number in times:
            times[number].append((float(start), float(start) + lasts))
        if place.isdigit():
            places.append((int(place), number, float(start)))

    picture = next(iter(streams(file, "video")), {"index": None})["index"]
    shown = [start for start, _ in times.get(picture, [])] or [0.0]
    first, last = min(shown), max(shown)
    return Contents(count.get(picture, 0), last - first, longest, _longest_pause(times, first, last),
                    _behind(places, picture, last))


def _steady_tracks(file: str) -> list[int]:
    """Numbers of the streams that should have packets all the time: the picture and the sound."""
    return [stream["index"] for stream in [*streams(file, "video")[:1], *streams(file, "audio")]]


def _longest_pause(times: dict[int, list[tuple[float, float]]], first: float, last: float) -> float:
    """The longest time in which one track or another is missing. Pauses of several tracks may overlap, and
    together they last longer than each of them."""
    pauses = []
    for packets in times.values():
        heard = first
        for start, end in [*sorted(packets), (last, last)]:
            if start - heard > SHORT_PAUSE:
                pauses.append((heard, start))
            heard = max(heard, end)
    longest, begin, end = 0.0, first, first
    for start, stop in sorted(pauses):
        begin, end = (start if start > end else begin), max(end, stop)
        longest = max(longest, end - begin)
    return longest


def _behind(places: list[tuple[int, int, float]], picture: int | None, last: float) -> dict[int, float]:
    """Compares every packet with the earliest picture that is still to come after its place in the file."""
    behind: dict[int, float] = {}
    coming = last
    for _, number, start in sorted(places, reverse=True):       # from the end of the file to its beginning
        if number == picture:
            coming = min(coming, start)
        else:
            behind[number] = max(behind.get(number, 0.0), coming - start)
    return behind


# ---------------------------------------------------------------- writing and checking

def waiting(longest: float, size: float, seconds: float) -> list:
    """Arguments for ffmpeg when it writes a film of `size` bytes and `seconds`.

    `longest` = for how long one subtitle stays, plus the pause of a track that is read together with the
    picture (see Contents). ffmpeg then holds the picture back until that is over. This part of the film waits
    in memory, so there has to be a limit: a line may stay for a whole film of many gigabytes."""
    affordable = MEMORY_SHARE * memory_gb()[1] * 2**30 * seconds / max(size, 1.0)
    if longest > affordable:
        print(f"note: one subtitle stays, or a sound track is missing, for {clock(longest)}; memory lets\n"
              f"  the picture wait for {clock(affordable)} only. If a track comes out too far behind, cut the\n"
              f"  subtitle into shorter ones or fill the sound with silence (audio_tools.py extract).")
    return ["-max_interleave_delta", round((USUAL_WAIT + min(longest, affordable)) * 1e6)]


def misplaced(film: Path) -> list[str]:
    """What a player would miss although it is in the file."""
    found, behind = [], contents_of(film).behind
    for kind, name in (("audio", "sound"), ("subtitle", "subtitle")):
        for number, stream in enumerate(streams(film, kind), 1):
            seconds = behind.get(stream["index"], 0.0)
            if seconds > TOO_LATE:
                found.append(f"{name} track {number} lies in the file up to {seconds:.1f} s behind its "
                             "picture, so a player misses a part of it")
    return found
