"""pictures.py -- the picture that is visible at a given moment.

  pictures_at(film, times, size=…, …)     [(time of the frame, picture)] for every wanted time

A frame stays on the screen until the next one comes, so the picture of a moment is the last frame that began
before it. A frame can only be decoded together with the frames before it, back to the nearest keyframe,
usually a few seconds away. Moments close to each other are therefore read in one go, distant ones separately.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common.media import clock, frames, hwaccel_args
from common.system import fail, safe_workers

ROUNDING = 0.005            # seconds; a time copied from somewhere is often rounded to hundredths
LEAD = 1.0                  # start this much earlier, to catch the frame that is already on the screen
LONGEST_GAP = 5.0           # up to this gap it is cheaper to read on than to start again from a keyframe
LONGEST_STRETCH = 30.0      # longer ones are divided, so that several can be read at the same time
MOST_DECODERS = 3           # more hardly speed anything up: they share the same decoder chip or processor
DECODER_GB = 1.0            # memory of one decoder with a 4K film


# ---------------------------------------------------------------- reading

def decoders(path: str | Path) -> int:
    """How many parts of a film may be read at the same time.

    The trial of the decoder chip runs here once, so that it does not run again in every thread."""
    hwaccel_args(path)
    return safe_workers(DECODER_GB, MOST_DECODERS)


def stretches(times: list[float]) -> list[list[float]]:
    """Divide sorted times into groups, each of them to be read in one go."""
    groups: list[list[float]] = []
    for time in times:
        if groups and time - groups[-1][-1] <= LONGEST_GAP and time - groups[-1][0] <= LONGEST_STRETCH:
            groups[-1].append(time)
        else:
            groups.append([time])
    return groups


def read_stretch(path: str | Path, times: list[float], lead: float = LEAD, **options) -> dict[float, tuple]:
    """{wanted time: (time of the frame, picture)} for one group of sorted times."""
    start = max(0.0, times[0] - lead)
    found, waiting = {}, deque(times)
    visible = None                              # the last frame that has appeared so far
    for frame in frames(path, start, times[-1] + ROUNDING + 0.001, **options):
        if visible is None and start > 0 and frame[0] > times[0] + ROUNDING:
            break                               # the frame visible at the first moment began before `start`
        while waiting and frame[0] > waiting[0] + ROUNDING:
            found[waiting.popleft()] = visible or frame
        visible = frame
    if visible is None:
        if start == 0:
            fail(f"No picture found at {clock(times[0], 3)} in {path}")
        return read_stretch(path, times, lead * 10, **options)
    return found | {time: visible for time in waiting}


def pictures_at(path: str | Path, times: list[float], **options) -> list[tuple]:
    """(time of the frame, picture) for every wanted time. `options` are those of common.media.frames:
    size, region, pix_fmt."""
    found: dict[float, tuple] = {}
    groups = stretches(sorted(set(times)))
    with ThreadPoolExecutor(decoders(path)) as pool:
        for part in pool.map(lambda group: read_stretch(path, group, **options), groups):
            found.update(part)
    return [found[time] for time in times]
