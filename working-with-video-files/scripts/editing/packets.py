"""packets.py -- what is inside a picture stream: frames in file order and places where decoding can start.

  read_packets(source, start, end)       packets of a stretch of a film
  copy_range(packets, first, end)        frames that can be copied without encoding them again
  frame_count(source)                    number of frames of the whole film
  frames_in(file, fps)                   numbers of the frames in a part of the result, in file order

A film is stored in decoding order, not in display order: a picture that others refer to comes before them
in the file, although it is shown after them. A cut by display time alone therefore breaks the last frames
before the cut, and H.264 decoders hide such damage without any message. Hence the attention to order here.
"""
from __future__ import annotations

import functools
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from common.media import run
from common.system import fail

if TYPE_CHECKING:
    from .film import Source

# Kinds of the units a stream consists of ("NAL units"), by their numbers in the standards of both codecs
UNITS = {
    "h264": {"entry": "5", "restart": "5", "picture": "1-5", "settings": "7"},
    "hevc": {"entry": "16-21", "restart": "19-20", "picture": "0-31", "settings": "33"},
}
FAR_BELOW = 1_000_000_000           # moves decoding times below all display times
REORDERING = 2.0                    # seconds: in the file a frame never lies farther than this from its place


@dataclass(frozen=True)
class Packets:
    """Packets of a stretch of a film in file order. One packet carries one frame."""
    frame: np.ndarray       # number of the frame; 0 is the first frame of the film
    entry: np.ndarray       # True where decoding can start: a picture that needs no earlier ones
    restart: np.ndarray     # True where, on top of that, the pictures are numbered from 0 again (IDR)
    settings: np.ndarray    # True where the packet brings its own settings of the decoder (size, colours…)
    data: np.ndarray        # checksum of the picture data, without headers and messages
    size: np.ndarray        # bytes
    off_grid: np.ndarray    # how far the display time is from an even rhythm, in frames


def _listings(source: Source, start: float, end: float) -> tuple[float, dict[str, dict]]:
    """The packets listed several times in one pass: all of them, and those with each kind of units. A listing
    is {number of the packet: (display time, bytes, checksum)}; the first value returned is the unit of time.

    After a seek ffmpeg guesses decoding times, and then "repairs" display times that look too early for
    them. Decoding times counted from far below prevent this, and the count links the listings."""
    numbered = f"setts=pts=PTS:dts=N-{FAR_BELOW}"
    kinds = UNITS.get(source.video.codec, {})
    filters = [numbered, *(f"{numbered},filter_units=pass_types={numbers}" for numbers in kinds.values())]
    seek = ["-ss", f"{start:.6f}"] if start > 0 else []
    command = ["ffmpeg", "-v", "error", "-nostdin", *seek, "-t", f"{end - start:.6f}", "-copyts",
               "-i", source.path, *["-map", f"0:{source.video.index}"] * len(filters), "-c", "copy"]
    for number, chain in enumerate(filters):
        command += [f"-bsf:v:{number}", chain]

    names = ["all", *kinds]
    tick, listings = 1.0, {name: {} for name in ("all", "entry", "restart", "picture", "settings")}
    for line in run([*command, "-f", "framecrc", "-"]).stdout.decode("utf-8", "replace").splitlines():
        if line.startswith("#tb 0:"):
            numerator, denominator = line.split(":")[1].split("/")
            tick = int(numerator) / int(denominator)
        elif not line.startswith("#"):
            listing, number, shown, _, size, checksum = [field.strip() for field in line.split(",")[:6]]
            if shown.lstrip("-").isdigit():             # "NOPTS": the file does not say when to show it
                listings[names[int(listing)]][int(number)] = (int(shown), int(size), int(checksum, 16))
    return tick, listings


@functools.lru_cache(maxsize=None)
def read_packets(source: Source, start: float, end: float) -> Packets:
    """Packets of the film between two moments, from the last entry point before `start`."""
    margin = 1.0
    while True:
        begin = max(0.0, start - margin)
        tick, listings = _listings(source, begin, end + REORDERING)
        packets = listings["all"]
        position = (np.array([shown for shown, _, _ in packets.values()], float) * tick
                    - source.zero - source.first_frame) * float(source.fps)
        frame = np.rint(position).astype(int)
        if begin == 0 or (len(frame) and frame[0] <= source.frame(start)):
            break
        margin *= 8             # formats without an index (MPEG-TS) may start reading after the wanted place
    marks = {name: np.array([number in listings[name] for number in packets], bool)
             for name in ("entry", "restart", "settings")}
    return Packets(frame=frame, **marks,
                   data=np.array([listings["picture"].get(number, (0, 0, 0))[2] for number in packets], int),
                   size=np.array([size for _, size, _ in packets.values()], int),
                   off_grid=np.abs(position - frame))


def frame_count(source: Source) -> int:
    """Number of frames up to the end of the picture (sound often lasts a little longer or shorter)."""
    for tail in (20.0, source.video.duration):
        packets = read_packets(source, max(0.0, source.video.duration - tail), source.video.duration)
        if len(packets.frame):
            return int(packets.frame.max()) + 1
    fail(f"{source.path.name}: the file does not say when its frames are shown. Put the stream into a "
         f"container first, for example: ffmpeg -framerate 25 -i {source.path.name} -c copy film.mkv")


def frames_in(file: Path, fps: Fraction) -> np.ndarray:
    """Numbers of the frames in a file whose picture starts at 0, in file order."""
    listing = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
                   "-of", "csv=p=0", file]).stdout.decode()
    times = [float(line.strip(",")) for line in listing.split()]
    return np.rint(np.array(times, float) * float(fps)).astype(int)


def copy_range(packets: Packets, first: int, end: int) -> tuple[int, int]:
    """Frames [a, b) inside [first, end) that can be copied as they are; a == b when there are none.

    A copy starts at an entry point. It may stop only where every frame stored before that place is shown
    before every frame stored after it: only then no copied frame misses a picture it refers to."""
    frame = packets.frame
    if not len(frame):
        return first, first
    latest_so_far = np.maximum.accumulate(frame)
    earliest_from_here = np.minimum.accumulate(frame[::-1])[::-1]
    before = np.concatenate([[-1], latest_so_far[:-1]])
    after = np.concatenate([earliest_from_here[1:], [np.iinfo(int).max]])

    starts = np.flatnonzero(packets.entry & (frame >= first) & (frame < end) & (before < frame))
    if not len(starts):
        return first, first
    a = frame[starts[0]]
    stops = np.flatnonzero((latest_so_far < after) & (latest_so_far >= a) & (latest_so_far < end))
    b = latest_so_far[stops[-1]] + 1 if len(stops) else a
    return int(a), int(b)
