"""timing.py -- times of frames and sound packets as they are stored in the file, and interlacing.

  track_start(film, stream)            when a track really begins
  read_packets(film, start, seconds)   {stream number: Packets}, for the whole file or a part of it
  frame_times([packets, …])            -> FrameTimes: how evenly the frames follow one another, keyframes
  holes([packets, …])                  where the sound stops for a moment
  scan_type(film, starts)              "progressive", "interlaced" or "telecined"

Reading packets does not decode anything, so it is as fast as the disk.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

from common.media import duration, run, tool
from common.system import Progress

REORDERED = 16                      # frames; files keep them in decoding order, so the last ones may lack
UNEVEN = 0.0025                     # seconds; MKV rounds times to a millisecond, so less than this is even
HOLE = 0.06                         # seconds; a hole in the sound that does not come from rounding
SCAN_SECONDS = 3.0                  # of every checked place are decoded to look for interlacing


# ---------------------------------------------------------------- packets

@dataclass
class Packets:
    """Times of one stream in one part of the file, in seconds as stored in the file."""
    starts: list[float]
    lengths: list[float]
    keys: list[float]               # starts of the keyframes


def track_start(path: str, stream: dict) -> float:
    """Time of the first packet. The header of an MKV says 0 even when a track begins much later."""
    first = run(["ffprobe", "-v", "error", "-select_streams", stream["index"], "-read_intervals", "%+#1",
                 "-show_entries", "packet=pts_time", "-of", "csv=p=0", path]).stdout.decode()
    number = re.match(r"-?[\d.]+", first)
    return max(float(stream.get("start_time") or 0), float(number[0]) if number else 0.0)


def read_packets(path: str, start: float = 0.0, seconds: float | None = None) -> dict[int, Packets]:
    """Packets of every stream from the keyframe before `start`: for so many `seconds`, or to the end."""
    interval = f"{start:.3f}%" + ("" if seconds is None else f"+{seconds}")
    where = ["-read_intervals", interval] if start or seconds else []
    command = [tool("ffprobe"), "-v", "error", *where, "-show_entries",
               "packet=stream_index,pts_time,duration_time,flags", "-of", "csv=p=0", path]
    found: dict[int, Packets] = {}
    progress = Progress("reading the file", duration(path))
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as process:
        for line in process.stdout:
            stream, time, length, flags, *_ = [*line.strip().split(","), "", "", ""]
            if not stream or time in ("", "N/A"):
                continue
            packets = found.setdefault(int(stream), Packets([], [], []))
            packets.starts.append(float(time))
            packets.lengths.append(0.0 if length == "N/A" else float(length))
            if "K" in flags:
                packets.keys.append(float(time))
            progress.update(float(time))
    return found


# ---------------------------------------------------------------- frames

@dataclass
class FrameTimes:
    """How evenly the frames follow one another."""
    usual: float                    # seconds from one frame to the next
    uneven: float                   # part of the frames that last longer or shorter than that
    repeated: list[float]           # times that two frames share
    missing: list[tuple]            # (time, length) of holes longer than one frame
    keyframes: list[float]          # distances between keyframes


def median(values: list[float]) -> float:
    return sorted(values)[len(values) // 2] if values else 0.0


def frame_times(parts: list[Packets]) -> FrameTimes:
    steps, repeated, missing, keyframes = [], [], [], []
    for part in parts:
        starts, keys = sorted(part.starts), sorted(part.keys)
        steps += [(b - a, a) for a, b in zip(starts, starts[1:-REORDERED])]
        keyframes += [b - a for a, b in zip(keys, [*keys[1:], starts[-1]])]     # after the last: at least
    usual = median([step for step, _ in steps])
    for step, time in steps:
        if step < usual / 4:
            repeated.append(time)
        elif step > 1.5 * usual:
            missing.append((time, step))
    uneven = sum(abs(step - usual) > UNEVEN for step, _ in steps) / max(1, len(steps))
    return FrameTimes(usual, uneven, repeated, missing, keyframes)


# ---------------------------------------------------------------- sound

def holes(parts: list[Packets]) -> list[tuple[float, float]]:
    """(time, length) of places where the next packet does not begin when the previous one ends."""
    found = []
    for part in parts:
        ends = [start + length for start, length in zip(part.starts, part.lengths)]
        found += [(end, following - end) for end, following in zip(ends, part.starts[1:])
                  if following - end > HOLE]
    return found


# ---------------------------------------------------------------- interlacing

def scan_type(path: str, starts: list[float]) -> str:
    """How the frames were made, judged by a few seconds in each place: what the file says is often wrong.

    "interlaced": every frame holds two moments. "telecined": a film with 24 frames a second was stretched to
    30, so two of every five frames repeat half of the lines of their neighbour."""
    counts = dict.fromkeys(("TFF", "BFF", "Progressive", "Neither", "Top", "Bottom"), 0)
    for start in starts:
        messages = run(["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-ss", start, "-t", SCAN_SECONDS,
                        "-i", path, "-map", "0:v:0", "-vf", "idet", "-f", "null", "-"]).stderr
        for line in messages.decode("utf-8", "replace").splitlines():
            if "Repeated Fields" in line or "Multi frame detection" in line:
                for name, number in re.findall(r"(\w+):\s*(\d+)", line):
                    if name in counts:
                        counts[name] += int(number)
    repeated = counts["Top"] + counts["Bottom"]
    interlaced = counts["TFF"] + counts["BFF"]
    if repeated > 0.2 * max(1, repeated + counts["Neither"]):
        return "telecined"
    return "interlaced" if interlaced > 0.6 * max(1, interlaced + counts["Progressive"]) else "progressive"
