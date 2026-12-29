"""on_black.py -- finds subtitles on plain black: on bars above and below the film, or bitmap subtitles.

Bright letters on black appear and vanish within one frame, so brightness alone gives the exact limits. OCR is
not needed here at all; later it gets a single averaged picture of every subtitle."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .found import Seen

ROW_GAP = 70                # px; lines of one subtitle are closer together than this
SAME_PIXELS = 0.75          # two shapes are the same text when they share this part of their pixels
UNCHANGED = 0.02            # a frame in which fewer pixels changed shows the same texts as the one before
SMALLEST = 6                # px; anything smaller is a speck
SOLID = 0.75                # a shape filled to this degree is a picture or a block, not letters

HALF = 0.5                  # a text that fades in or out counts as visible from this part of its brightness
FADE_GAP = 4                # frames; the pieces of a flickering or fading text are closer together than this
INSIDE = 0.8                # a dimmer shape in a fade lies inside the brighter one to this degree
SAME_HEIGHT = 0.7           # and is nearly as high; otherwise a line was added, and that is another subtitle

MARGIN = 24                 # px of black around the averaged picture; readers want some room around a text

Box = tuple[int, int, int, int]                 # left, top, right, bottom in pixels of the strip


@dataclass
class Shape:
    """Bright pixels that belong together: usually one subtitle with all its lines."""
    first: int                                  # number of the first and of the last frame
    last: int
    box: Box
    mask: np.ndarray                            # which pixels inside the box are bright
    sum: np.ndarray = field(repr=False)         # sum of the frames inside the box, for the averaged picture
    count: int = 1
    brightness: list[int] = field(default_factory=list, repr=False)         # of its letters, frame by frame

    @property
    def size(self) -> int:
        return int(np.count_nonzero(self.mask))

    @property
    def height(self) -> int:
        return self.box[3] - self.box[1]


# ---------------------------------------------------------------- shapes in one frame

def shapes_in(mask: np.ndarray, gap: int) -> list[Box]:
    """Boxes around the texts of a frame. Rows of black separate an upper from a lower text, columns of black
    wider than `gap` separate two texts next to each other."""
    boxes = []
    for top, bottom in _groups(mask.any(1), ROW_GAP):
        for left, right in _groups(mask[top:bottom].any(0), gap):
            rows = np.flatnonzero(mask[top:bottom, left:right].any(1))
            boxes.append((left, top + int(rows[0]), right, top + int(rows[-1]) + 1))
    return boxes


def _groups(bright: np.ndarray, gap: int) -> list[tuple[int, int]]:
    """(start, end) of the stretches of bright rows or columns, joined across gaps of up to `gap` pixels."""
    places = np.flatnonzero(bright)
    if not len(places):
        return []
    parts = np.split(places, np.flatnonzero(np.diff(places) > gap) + 1)
    return [(int(part[0]), int(part[-1]) + 1) for part in parts]


def _overlay(a_box: Box, a: np.ndarray, b_box: Box, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Both masks placed in one rectangle, so that they can be compared pixel by pixel."""
    left, top = min(a_box[0], b_box[0]), min(a_box[1], b_box[1])
    size = (max(a_box[3], b_box[3]) - top, max(a_box[2], b_box[2]) - left)
    placed = []
    for box, mask in ((a_box, a), (b_box, b)):
        whole = np.zeros(size, bool)
        whole[box[1] - top:box[3] - top, box[0] - left:box[2] - left] = mask
        placed.append(whole)
    return placed[0], placed[1]


def _is_same(shape: Shape, box: Box, mask: np.ndarray) -> bool:
    if box[2] <= shape.box[0] or box[0] >= shape.box[2] or box[3] <= shape.box[1] or box[1] >= shape.box[3]:
        return False
    a, b = _overlay(shape.box, shape.mask, box, mask)
    return np.count_nonzero(a & b) >= SAME_PIXELS * np.count_nonzero(a | b)


def _continues(earlier: Shape, later: Shape) -> bool:
    """The same text at another brightness, or a line that is still being written letter by letter: nearly all
    bright pixels of the smaller shape are bright in the larger one."""
    if min(earlier.height, later.height) < SAME_HEIGHT * max(earlier.height, later.height):
        return False
    a, b = _overlay(earlier.box, earlier.mask, later.box, later.mask)
    return np.count_nonzero(a & b) >= INSIDE * min(earlier.size, later.size)


# ---------------------------------------------------------------- from frame to frame

class BlackFinder:
    """Follows the shapes in a strip of the picture from frame to frame."""

    def __init__(self, level: int, gap: int, film_above: bool = False, film_below: bool = False):
        self.level, self.gap = level, gap       # brightness of letters; gap between texts next to each other
        self.film_above, self.film_below = film_above, film_below       # where the strip borders on the film
        self.previous: np.ndarray | None = None
        self.next = 0                           # number of the frame expected next
        self.live: list[Shape] = []
        self.recent: list[Shape] = []           # ended a moment ago; the next shape may continue them

    def feed(self, number: int, time: float, strip: np.ndarray) -> list[Seen]:
        """Take the next frame (gray); return the subtitles that are complete. The time is not needed here."""
        mask = strip > self.level
        if not self._is_unchanged(mask):
            self._compare(number, strip, mask)
        self.previous, self.next = mask, number + 1
        for shape in self.live:
            picture = _cut(strip, shape.box)
            shape.last = number
            shape.brightness.append(int(picture.max()))
            if number > shape.first and (number - shape.first) % 2 == 0:        # every second frame is enough
                shape.sum += picture
                shape.count += 1
        return self._complete(number)

    def finish(self) -> list[Seen]:
        for shape in self.live:
            self._end(shape)
        self.live = []
        return self._complete(None)

    @property
    def oldest(self) -> int:
        """First frame of the oldest text that is not complete yet; without one, the next frame."""
        return min([self.next, *(shape.first for shape in [*self.live, *self.recent])])

    def _is_unchanged(self, mask: np.ndarray) -> bool:
        if self.previous is None:
            return False
        changed = np.count_nonzero(self.previous ^ mask)
        return changed == 0 or (bool(self.live) and changed < UNCHANGED * np.count_nonzero(self.previous))

    def _compare(self, number: int, strip: np.ndarray, mask: np.ndarray) -> None:
        """Which shapes go on, which are new, and which have ended."""
        going_on = []
        for box in shapes_in(mask, self.gap):
            part = _cut(mask, box)
            shape = next((shape for shape in self.live if _is_same(shape, box, part)), None)
            if shape is None:
                shape = Shape(number, number, box, part.copy(), _cut(strip, box).astype(np.uint32))
            if self._looks_like_text(shape, len(mask)):
                going_on.append(shape)
        for shape in self.live:
            if not any(shape is other for other in going_on):
                self._end(shape)
        self.live = going_on

    def _looks_like_text(self, shape: Shape, strip_height: int) -> bool:
        """Not a speck, not a solid block, and not the film itself reaching into the strip."""
        left, top, right, bottom = shape.box
        touches_film = (self.film_above and top == 0) or (self.film_below and bottom == strip_height)
        return (min(right - left, bottom - top) >= SMALLEST and not touches_film
                and shape.size < SOLID * (right - left) * (bottom - top))

    def _end(self, shape: Shape) -> None:
        """Join the shape with the piece before it if both are one text that flickers, brightens or fades."""
        for earlier in reversed(self.recent):
            if 0 < shape.first - earlier.last <= FADE_GAP and _continues(earlier, shape):
                earlier.brightness += [0] * (shape.first - earlier.last - 1) + shape.brightness
                earlier.last = shape.last
                if shape.size > earlier.size:       # the averaged picture comes from the brightest piece
                    earlier.box, earlier.mask = shape.box, shape.mask
                    earlier.sum, earlier.count = shape.sum, shape.count
                return
        self.recent.append(shape)

    def _complete(self, number: int | None) -> list[Seen]:
        """Ended shapes that nothing on the screen can continue any more."""
        def may_continue(shape: Shape) -> bool:
            return number is not None and (number - shape.last <= FADE_GAP or any(
                live.first - shape.last <= FADE_GAP and _continues(shape, live) for live in self.live))
        waiting = [shape for shape in self.recent if may_continue(shape)]
        complete = [shape for shape in self.recent if not any(shape is other for other in waiting)]
        self.recent = waiting
        return [_as_seen(shape) for shape in complete]


def _cut(strip: np.ndarray, box: Box) -> np.ndarray:
    return strip[box[1]:box[3], box[0]:box[2]]


def _as_seen(shape: Shape) -> Seen:
    visible = np.flatnonzero(np.array(shape.brightness) >= HALF * max(shape.brightness))
    average = (shape.sum / shape.count).round().astype(np.uint8)
    return Seen(shape.first + int(visible[0]), shape.first + int(visible[-1]) + 1, shape.box,
                np.pad(average, MARGIN))
