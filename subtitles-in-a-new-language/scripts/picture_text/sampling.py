"""sampling.py -- a quick look at a film: pictures from evenly spread moments, without decoding the rest."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from common.media import frames, video_info

AT_ONCE = 4                 # programs that decode at the same time
KEYFRAMES_FROM = 12.0       # s between two moments from which the nearest keyframe will do; it is much faster


def pictures_from(video: str | Path, count: int, start: float = 0.0, end: float | None = None,
                  region: tuple[int, int, int, int] | None = None, size: tuple[int, int] | None = None,
                  pix_fmt: str = "rgb24") -> list[np.ndarray]:
    """One picture from each of `count` equal parts of the film; fewer if the film is very short."""
    info = video_info(video)
    end = min(end or info.duration, info.duration)
    count = max(1, min(count, int((end - start) * info.fps)))
    step = (end - start) / count

    def picture_at(moment: float) -> np.ndarray | None:
        for keyframes_only in ([True, False] if step >= KEYFRAMES_FROM else [False]):
            for _, picture in frames(video, moment, moment + step / 2, region=region, size=size,
                                     pix_fmt=pix_fmt, keyframes_only=keyframes_only):
                return picture
        return None

    with ThreadPoolExecutor(AT_ONCE) as pool:
        pictures = pool.map(picture_at, [start + (k + 0.5) * step for k in range(count)])
        return [picture for picture in pictures if picture is not None]
