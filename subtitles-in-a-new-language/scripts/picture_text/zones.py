"""zones.py -- where in the picture does text keep appearing? Judged from pictures taken all over the film.

Subtitles always stand on the same rows, whatever they say; a watermark always says the same; signs in the
film are scattered; a text that is seen at different heights scrolls. So rows on which many different texts
were seen are a zone of subtitles."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .lines import Box, Line, similarity

BLACK = 20                  # brightness (0 to 255) up to which a row or column of pixels counts as black
CROWDED = 7                 # a picture with more lines shows credits or a document, not subtitles
PERMANENT = 0.25            # the same text in this part of all pictures is a watermark
MIN_PICTURES = 3            # a zone needs at least this many pictures and as many different texts …
ZONE_SHARE = 0.03           # … and this part of all pictures
SIDE = 13.0                 # % of the width; a text farther from the centre than this stands at a side
SAME_SIZE = (0.6, 1.7)      # height of a line of subtitles compared with the usual one
SAME_ROW = 3.0              # % of the height; a text seen farther from its first place than this moves
SECOND_LINE = 7             # % of the height; rows closer than this belong to the same subtitle

Seen = tuple[int, Line]     # number of a picture, and a line in it with a box in % of the picture


@dataclass
class Zone:
    """Rows of the picture on which text keeps appearing, or a permanent text."""
    kind: str                       # "dialogue" (bottom), "middle", "top", "side" or "watermark"
    box: Box                        # in % of the picture
    share: float                    # part of the pictures that have text there
    line_height: float              # % of the height of the picture
    texts: list[str]                # different texts, in the order of the film


# ---------------------------------------------------------------- black bars

def black_bars(pictures: list[np.ndarray]) -> tuple[int, int, int, int]:
    """Thickness of the black bars in pixels: (top, bottom, left, right).

    The median of a row stays black even where a subtitle stands: letters cover less than half of it."""
    grays = [picture[..., 1] if picture.ndim == 3 else picture for picture in pictures]
    return (*_dark_edges(np.array([np.median(gray, axis=1) for gray in grays])),
            *_dark_edges(np.array([np.median(gray, axis=0) for gray in grays])))


def _dark_edges(medians: np.ndarray) -> tuple[int, int]:
    """How many rows (or columns) at both ends are black in nearly all pictures."""
    film = np.flatnonzero((medians > BLACK).mean(0) > 0.05)
    return (int(film[0]), medians.shape[1] - 1 - int(film[-1])) if len(film) else (0, 0)


# ---------------------------------------------------------------- zones of text

def find_zones(pictures: list[list[Line]]) -> list[Zone]:
    """Zones of text, given the lines of every picture with boxes in % of the picture."""
    count = len(pictures)
    lines = [(n, line) for n, found in enumerate(pictures) if len(found) <= CROWDED for line in found]
    watermarks, lines = _permanent_texts(lines, count)
    lines = _without_moving_texts(lines)
    zones = []
    for side in ("left", "centre", "right"):
        here = [(n, line) for n, line in lines if _side_of(line.box) == side]
        for first, last in _busy_rows(here, count):
            on_rows = [(n, line) for n, line in here if first <= _middle(line.box)[1] <= last]
            zone = _as_zone(on_rows, side, count)
            if zone:
                zones.append(zone)
    order = ("dialogue", "top", "side", "middle")
    return sorted(zones, key=lambda zone: (order.index(zone.kind), -zone.share)) + watermarks


def _middle(box: Box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def _side_of(box: Box) -> str:
    middle = _middle(box)[0]
    return "left" if middle < 50 - SIDE else "right" if middle > 50 + SIDE else "centre"


def _permanent_texts(lines: list[Seen], count: int) -> tuple[list[Zone], list[Seen]]:
    """The same text at the same place in a large part of the film: (watermarks, all other lines)."""
    groups: list[list[Seen]] = []
    for number, line in lines:
        group = next((group for group in groups if _same_spot(group[0][1], line)), None)
        if group:
            group.append((number, line))
        else:
            groups.append([(number, line)])
    enough = max(4, PERMANENT * count)
    permanent = [[line for _, line in group] for group in groups if len(group) >= enough]
    others = [seen for group in groups if len(group) < enough for seen in group]
    return [Zone("watermark", _around(group), len(group) / count, _usual_height(group), [group[0].text])
            for group in permanent], others


def _same_spot(a: Line, b: Line) -> bool:
    (x, y), (x2, y2) = _middle(a.box), _middle(b.box)
    return abs(x - x2) < 3 and abs(y - y2) < 2 and similarity(a.text, b.text) > 0.7


def _without_moving_texts(lines: list[Seen]) -> list[Seen]:
    """Leave out crawls, credits and signs that a moving camera passes."""
    def moves(line: Line) -> bool:
        height = _middle(line.box)[1]
        return any(abs(_middle(other.box)[1] - height) > SAME_ROW and similarity(other.text, line.text) > 0.8
                   for _, other in lines)
    return [(number, line) for number, line in lines if not moves(line)]


def _busy_rows(lines: list[Seen], count: int) -> list[tuple[float, float]]:
    """Ranges of rows (in %) on which enough pictures have a line of text."""
    seen_in: list[set[int]] = [set() for _ in range(102)]
    for number, line in lines:
        seen_in[min(100, max(0, round(_middle(line.box)[1])))].add(number)
    enough = max(MIN_PICTURES, ZONE_SHARE * count)
    ranges: list[list[int]] = []
    for row in range(101):
        if len(seen_in[row] | seen_in[row + 1]) < enough:
            continue
        if ranges and row - ranges[-1][1] <= SECOND_LINE:
            ranges[-1][1] = row + 1
        else:
            ranges.append([row, row + 1])
    return [(first - 0.6, last + 0.6) for first, last in ranges]


def _as_zone(seen: list[Seen], side: str, count: int) -> Zone | None:
    """A zone, if the lines have letters of one size and say different things."""
    if not seen:
        return None
    usual = _usual_height([line for _, line in seen])
    seen = [(n, line) for n, line in seen if SAME_SIZE[0] * usual <= line.height <= SAME_SIZE[1] * usual]
    pictures = {n for n, _ in seen}
    texts: list[str] = []
    for _, line in seen:
        if not any(similarity(line.text, text) > 0.7 for text in texts):
            texts.append(line.text)
    if min(len(pictures), len(texts)) < MIN_PICTURES or len(pictures) < ZONE_SHARE * count:
        return None
    box = _around([line for _, line in seen])
    height = _middle(box)[1]
    kind = "side" if side != "centre" else "top" if height < 35 else "dialogue" if height > 65 else "middle"
    return Zone(kind, box, len(pictures) / count, usual, texts)


def _usual_height(lines: list[Line]) -> float:
    return float(np.median([line.height for line in lines]))


def _around(lines: list[Line]) -> Box:
    """Box around nearly all lines; a single stray reading does not stretch it."""
    left, top, right, bottom = np.array([line.box for line in lines]).T
    return (float(np.percentile(left, 2)), float(np.percentile(top, 5)),
            float(np.percentile(right, 98)), float(np.percentile(bottom, 95)))
