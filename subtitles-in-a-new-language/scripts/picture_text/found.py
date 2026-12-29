"""found.py -- a subtitle found in the film, before the readers have the last word on its text.

The finders (over_film.py, on_black.py) count in frames and in pixels of their strip and return `Seen`. In
seconds and in percent of the whole picture it becomes `Found`, which can be kept in a journal."""
from __future__ import annotations

import base64
import io
from dataclasses import asdict, dataclass
from typing import NamedTuple

import numpy as np

from .lines import Box


class Seen(NamedTuple):
    """What a finder reports. In the averaged picture the letters are as sharp as in a single frame, while the
    moving background is blurred, so readers make fewer mistakes on it."""
    start: int                      # number of the first frame with the text
    end: int                        # number of the first frame without it
    box: Box                        # in pixels of the strip
    picture: np.ndarray             # averaged picture of the text with a margin
    text: str = ""                  # what single frames said; empty when only the average will be read
    confidence: float = 0.0
    unread: bool = False            # new letters that the reader did not recognise in single frames


@dataclass
class Found:
    """The same in seconds and in percent of the whole picture."""
    start: float
    end: float
    box: Box
    picture: bytes                  # PNG
    text: str
    confidence: float
    cut: bool                       # the text touches the edge of the region, so a part may be missing
    unread: bool = False            # single frames showed letters that the reader did not recognise

    def as_json(self) -> dict:
        return {**asdict(self), "picture": base64.b64encode(self.picture).decode("ascii")}

    @classmethod
    def from_json(cls, data: dict) -> "Found":
        return cls(**{**data, "box": tuple(data["box"]), "picture": base64.b64decode(data["picture"])})


# ---------------------------------------------------------------- pictures

def to_png(picture: np.ndarray) -> bytes:
    from PIL import Image
    buffer = io.BytesIO()
    Image.fromarray(picture).save(buffer, "PNG")
    return buffer.getvalue()


def from_png(data: bytes) -> np.ndarray:
    from PIL import Image
    return np.asarray(Image.open(io.BytesIO(data)))


def enlarge(picture: np.ndarray, factor: float) -> np.ndarray:
    from PIL import Image
    if factor == 1:
        return picture
    size = (round(picture.shape[1] * factor), round(picture.shape[0] * factor))
    return np.asarray(Image.fromarray(picture).resize(size, Image.BICUBIC))
