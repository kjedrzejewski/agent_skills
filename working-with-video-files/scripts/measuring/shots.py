"""shots.py -- every frame of a film measured once; hard cuts and black passages.

  measure(film, start, end)       a part of the film -> Measured, one entry per frame
  measure_film(film)              the whole film, or its beginning; kept in the cache folder of the system
  find_cuts(measured, fps)        numbers of the frames that begin a new shot
  find_black(measured)            black passages as (first frame, first frame after it)

Every frame is reduced to 96×54 grey points. The top and bottom 15% are left out of the comparison, because
subtitles and black bars are there. A cut is a sudden change of brightness, much larger than the motion around
it, that a change of light alone does not explain: then whole areas become brighter or darker, while the
outlines stay.
"""
from __future__ import annotations

import hashlib
import io
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Callable

import numpy as np

from common.media import duration, frames, video_info
from common.system import Progress, cache_dir, write_file

from .pictures import decoders

WIDTH, HEIGHT = 96, 54              # small enough for speed, large enough to notice a white caption on black
MIDDLE = slice(8, 46)               # rows without the top and bottom 15%
TINY = (16, 9)                      # an even smaller copy: averages of areas of 6×6 points
TINY_MIDDLE = slice(2, 7)           # its rows that lie completely within MIDDLE
LEAD = 2                            # seconds read before a stretch, so that its first frame can be compared
PART = 300                          # seconds; a film is measured in parts of this length
VERSION = 1                         # change it when the measurement changes: old results are then ignored

LEAST_CHANGE = 4.0                  # brightness, 0–255; smaller changes are noise and compression
TIMES_THE_USUAL = 1.8               # a cut changes the picture this many times more than the motion around…
AROUND = 0.5                        # …within this many seconds on each side
ALONE = 1.5                         # …and this many times more than the frame before and after: quick camera
                                    # movements and animated transitions change several frames in a row
CALM, ABOVE = 4.0, 1.15             # the same beside a shot with fast motion: against its calm and fast side
SAME_OUTLINES, NEW_OUTLINES = 0.35, 0.1         # correlation; within a shot usually above 0.5, across a cut 0
SMOOTH = 0.85                       # part of the change left after averaging areas: 1 light, 0.6 objects
FAINT_EDGE = 8.0                    # brightness; stronger edges count alike, or a logo would outweigh a scene
FLASH = 0.12                        # seconds; a flash of light is over after this time
BLACK = 24                          # brightness below which a frame is black; compression leaves some noise
BRIGHTEST_POINTS = 18               # out of 3648; a caption on black has more points than that
SHORTEST_BLACK = 5                  # frames


# ---------------------------------------------------------------- measuring

@dataclass
class Measured:
    """What is known about each frame. All arrays have one entry per frame."""
    times: np.ndarray
    change: np.ndarray              # mean difference of brightness from the previous frame
    outlines: np.ndarray            # how much of the outlines was there FLASH seconds ago: 1 all, 0 nothing
    brightest: np.ndarray           # brightness that only BRIGHTEST_POINTS of the picture reach
    tiny: np.ndarray                # the picture as 16×9 grey points

    def __add__(self, other: Measured) -> Measured:
        """The frames of `other` after the frames of this part."""
        names = [entry.name for entry in fields(self)]
        return Measured(*(np.concatenate([getattr(self, name), getattr(other, name)]) for name in names))


def flash_frames(fps: float) -> int:
    """How many frames a flash of light may last."""
    return max(3, round(FLASH * fps))


def outlines_of(middle: np.ndarray) -> np.ndarray:
    """Differences between neighbouring points, down and across, as a vector of length 1."""
    steps = np.concatenate([np.diff(middle, axis=0)[:, 1:].ravel(), np.diff(middle, axis=1)[1:].ravel()])
    steps = steps / (np.abs(steps) + FAINT_EDGE)
    return steps / (np.linalg.norm(steps) + 1e-3)


def measure(path: str | Path, start: float, end: float,
            report: Callable[[float], None] = lambda seconds: None) -> Measured:
    """Measure the frames that appear from `start` to `end`. `report` is told how many seconds are done."""
    earlier: deque = deque(maxlen=flash_frames(video_info(path).fps))       # (points, outlines) of frames
    rows = []
    for time, picture in frames(path, max(0, start - LEAD), end, size=(WIDTH, HEIGHT), pix_fmt="gray"):
        middle = picture[MIDDLE].astype(np.float32)
        outlines = outlines_of(middle)
        if time > start - 1e-6:
            change = np.abs(middle - earlier[-1][0]).mean() if earlier else 0.0
            same = outlines @ earlier[0][1] if earlier else 0.0
            brightest = np.partition(middle.ravel(), -BRIGHTEST_POINTS)[-BRIGHTEST_POINTS]
            tiny = picture.reshape(TINY[1], HEIGHT // TINY[1], TINY[0], WIDTH // TINY[0]).mean((1, 3))
            rows.append((time, change, same, brightest, tiny))
            report(time - start)
        earlier.append((middle, outlines))
    columns = list(zip(*rows)) or [[], [], [], [], np.empty((0, TINY[1], TINY[0]))]
    kinds = (np.float64, np.float32, np.float32, np.uint8, np.uint8)
    return Measured(*(np.array(column, kind) for column, kind in zip(columns, kinds)))


# ---------------------------------------------------------------- the whole film, with a cache

def cache_folder(path: str | Path) -> Path:
    """A folder in the system's cache that belongs to this very version of the file."""
    info = Path(path).stat()
    identity = f"{Path(path).name}|{info.st_size}|{info.st_mtime_ns}|{VERSION}"
    return cache_dir("video-skills") / "frames" / hashlib.sha1(identity.encode()).hexdigest()[:16]


def measure_part(path: str | Path, start: int, end: float, report: Callable[[float], None]) -> Measured:
    """One part of a film, from the cache if it has been measured before."""
    file = cache_folder(path) / f"{start:06d}.npz"
    if file.exists():
        with np.load(file) as saved:
            part = Measured(**saved)
    else:
        part = measure(path, start, end, report)
        longest_step = np.diff(part.times).max(initial=0.0)
        if len(part.times) and end - part.times[-1] <= max(1.0, 3 * longest_step):      # not after Ctrl-C
            data = io.BytesIO()
            np.savez_compressed(data, **vars(part))
            write_file(file, data.getvalue())
    report(end - start)
    return part


def measure_film(path: str | Path, end: float | None = None) -> Measured:
    """The film from its start to `end`, or the whole film; several parts are read at the same time."""
    length = duration(path)
    last = min(end or length, length)
    parts = [(start, min(start + PART, length)) for start in range(0, int(np.ceil(last)), PART)]
    progress, done = Progress(f"measuring {Path(path).name}", parts[-1][1]), {}

    def measure_and_report(part: tuple[int, float]) -> Measured:
        def report(seconds: float) -> None:
            done[part] = seconds
            progress.update(sum(done.copy().values()))
        return measure_part(path, *part, report)

    with ThreadPoolExecutor(decoders(path)) as pool:
        measured = list(pool.map(measure_and_report, parts))
    return sum(measured[1:], measured[0])


# ---------------------------------------------------------------- cuts and black

def usual_motion(change: np.ndarray, side: int) -> tuple[np.ndarray, np.ndarray]:
    """For every frame, how much the `side` frames before it and after it usually change."""
    pairs = np.maximum(change, np.append(0, change[:-1]))       # where frames repeat, every other change is 0
    padded = np.pad(pairs, (side, side + 1), "edge")
    medians = np.median(np.lib.stride_tricks.sliding_window_view(padded, side), axis=1)
    return medians[:len(change)], medians[side + 2:]


def find_cuts(measured: Measured, fps: float) -> np.ndarray:
    """Numbers of the frames that begin a new shot."""
    change, flash = measured.change, flash_frames(fps)
    if not len(change):
        return np.array([], int)
    before2, before, _, after, _ = np.lib.stride_tricks.sliding_window_view(np.pad(change, 2), 5).T
    # Outlines count as old when they are there at once, or when a flash would be over.
    later = np.append(measured.outlines[flash - 1:], np.zeros(min(flash - 1, len(change))))
    outlines = np.maximum(measured.outlines, later)
    all_new = outlines < NEW_OUTLINES

    motion = usual_motion(change, max(1, round(AROUND * fps)))
    expected = np.where(all_new, np.minimum(*motion), np.maximum(*motion))
    sudden = change > np.maximum(LEAST_CHANGE, TIMES_THE_USUAL * expected + 1)

    calmer, faster = np.minimum(before, after), np.maximum(before, after)
    alone = change > ALONE * faster
    beside_motion = all_new & (change > CALM * calmer) & (change > ABOVE * faster)
    blended = np.minimum(before, change) > ALONE * np.maximum(before2, after)       # a frame mixes two shots

    areas = np.abs(np.diff(measured.tiny[:, TINY_MIDDLE].astype(np.float32), axis=0)).mean((1, 2))
    only_light = (outlines >= SAME_OUTLINES) & (np.append(0, areas) > SMOOTH * change)
    return np.flatnonzero(sudden & (alone | beside_motion | blended) & ~only_light)


def find_black(measured: Measured) -> list[tuple[int, int]]:
    """Black passages as (first frame, first frame after it)."""
    return [(a, b) for a, b in runs(measured.brightest < BLACK) if b - a >= SHORTEST_BLACK]


def runs(condition: np.ndarray) -> list[tuple[int, int]]:
    """Unbroken stretches in which the condition holds, as (first, one after the last)."""
    edges = np.flatnonzero(np.diff(np.concatenate([[False], condition, [False]]).astype(np.int8)))
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2])]
