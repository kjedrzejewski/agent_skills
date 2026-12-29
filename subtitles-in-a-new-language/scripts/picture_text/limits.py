"""limits.py -- exact first and last frame of texts that were read only once per second.

Around the first and the last reading of a text all frames are decoded, and the edges of its letters show
where it begins and ends. That works for texts that stand still; a sign filmed by a moving camera keeps
its rough limits."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common.media import Video, frames, video_info
from common.system import Progress

from .lines import Box
from .pattern import EdgePattern
from .screen import ScreenText

AT_ONCE = 4                 # programs that decode at the same time
KNOWN = 0.2                 # s next to a reading in which the text is expected to stand still
NEIGHBOUR = 2               # frames from the one that was read to the one that must show the same
LARGEST = 960               # px; the cut-out is reduced to this width, which is plenty for comparing edges
ROOM = 0.5                  # part of the letter height added around the box


def find_exact_limits(video: Path, texts: list[ScreenText], step: float) -> None:
    """Replace `first` and `last` (times of readings, `step` seconds apart) by exact limits where possible."""
    info = video_info(video)
    progress = Progress("finding exact limits", len(texts))

    def refine(text: ScreenText) -> None:
        start = _find_limit(video, info, text.boxes[0], text.first, -step)
        end = _find_limit(video, info, text.boxes[-1], text.last, step)
        if start is not None and end is not None:
            text.first, text.last, text.exact = start, end, True

    with ThreadPoolExecutor(AT_ONCE) as pool:
        for done, _ in enumerate(pool.map(refine, texts), 1):
            progress.update(done)


def _find_limit(video: Path, info: Video, box: Box, time: float, distance: float) -> float | None:
    """Follow the text from `time` back (negative distance) or forward, at most as far as `distance`.

    Returns the time of its first frame, or that of the first frame without it; None if it moves."""
    back = distance < 0
    begin = max(0.0, time + distance if back else time - KNOWN)
    finish = time + KNOWN if back else time + distance + KNOWN
    region, size, place = _cut_out(info, box)
    found = list(frames(video, begin, finish, region=region, size=size, pix_fmt="gray"))
    times, pictures = [moment for moment, _ in found], [picture for _, picture in found]
    read = max((i for i, moment in enumerate(times) if moment <= time + 1e-3), default=None)
    if read is None:
        return None
    # The frame that was read shows the text for certain; its neighbour tells whether the text stands still.
    pattern = EdgePattern(place, pictures[read])
    neighbour = read + NEIGHBOUR if back else read - NEIGHBOUR
    if not 0 <= neighbour < len(pictures) or not pattern.shows(pictures[neighbour]):
        return None
    last = pattern.follow(pictures, read, -1 if back else 1)
    if back:
        return times[last]
    return times[last + 1] if last + 1 < len(times) else times[last] + float(1 / info.fps)


def _cut_out(info: Video, box: Box) -> tuple[tuple[int, int, int, int], tuple[int, int], Box]:
    """(region in pixels, its size after reduction, place of the text inside the reduced cut-out)."""
    left, right = box[0] * info.width / 100, box[2] * info.width / 100
    top, bottom = box[1] * info.height / 100, box[3] * info.height / 100
    room = ROOM * (bottom - top)
    x, y = max(0, int(left - room)), max(0, int(top - room))
    width = min(info.width, int(right + room) + 1) - x
    height = min(info.height, int(bottom + room) + 1) - y
    scale = min(1.0, LARGEST / width)
    place = ((left - x) * scale, (top - y) * scale, (right - x) * scale, (bottom - y) * scale)
    return (x, y, width, height), (max(8, round(width * scale)), max(8, round(height * scale))), place
