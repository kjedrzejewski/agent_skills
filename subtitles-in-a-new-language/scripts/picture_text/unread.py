"""unread.py -- letters that no reader recognised: may they be a subtitle?

A text that nobody can read must not vanish without a word, but sharp edges in the film look like letters, too.
Subtitles keep to their places, so only what stands like the others is worth a look."""
from __future__ import annotations

import numpy as np

from .lines import Box

FEW = 5                     # with fewer subtitles than this their usual place is not known
ASIDE = 3.0                 # % of the width by which a subtitle may be off the usual place
LOWEST, HIGHEST = 0.7, 2.6  # height of a possible subtitle in usual lines: a small one, or two lines
BEYOND = 0.25               # part of a line by which it may stand higher or lower than any that was read
SIDE = 13.0                 # % of the width; a text farther from the centre than this stands at a side


def position_of(box: Box) -> int:
    """Place as on a numeric keypad: 2 bottom centre, 8 top centre; 1, 3, 7, 9 at the sides."""
    middle_x, middle_y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    row = 7 if middle_y < 40 else 4 if middle_y < 60 else 1
    column = 0 if middle_x < 50 - SIDE else 2 if middle_x > 50 + SIDE else 1
    return row + column


class UsualPlaces:
    """Where the subtitles of this film stand. Every place on the keypad has its own habits: dialogue in the
    middle of the picture is centred, a song at the side begins at its left edge."""

    def __init__(self, subtitles: list[tuple[Box, str]]):
        """`subtitles`: box in % of the picture, and text."""
        self.known = len(subtitles) >= FEW
        groups: dict[int, list[tuple[Box, str]]] = {}
        for box, text in subtitles:
            groups.setdefault(position_of(box), []).append((box, text))
        self.places = {position: _Place(group) for position, group in groups.items() if len(group) >= FEW}

    def fit(self, box: Box) -> bool:
        """Whether a subtitle may stand here."""
        place = self.places.get(position_of(box))
        return place.fits(box) if place else not self.known


class _Place:
    def __init__(self, group: list[tuple[Box, str]]):
        boxes = np.array([box for box, _ in group])
        lines = np.array([text.count("\n") + 1 for _, text in group])
        self.line = float(np.median((boxes[:, 3] - boxes[:, 1]) / lines))       # height of one line
        self.top, self.bottom = float(boxes[:, 1].min()), float(boxes[:, 3].max())
        edges = np.array([_edges(box) for box in boxes])
        usual = np.median(edges, axis=0)
        self.common = int(np.median(np.abs(edges - usual), axis=0).argmin())    # the edge they share
        self.usual = float(usual[self.common])

    def fits(self, box: Box) -> bool:
        return (LOWEST * self.line <= box[3] - box[1] <= HIGHEST * self.line
                and box[1] >= self.top - BEYOND * self.line and box[3] <= self.bottom + BEYOND * self.line
                and abs(_edges(box)[self.common] - self.usual) <= ASIDE)


def _edges(box: Box) -> tuple[float, float, float]:
    """Left edge, middle and right edge."""
    return box[0], (box[0] + box[2]) / 2, box[2]
