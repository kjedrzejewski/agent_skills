"""pattern.py -- the edges of letters: where has a new text appeared, and in which frames is it visible?

Letters stand still while the film moves behind them. Edges that appear and then do not move are therefore
a sign of a new text, and edges that stay the same from frame to frame are its letters: comparing them with
any other frame tells whether the text is there. This needs no OCR, works for every colour and script, and
is exact to the frame."""
from __future__ import annotations

from typing import NamedTuple, Sequence

import numpy as np

from .lines import Box

# Where has a text appeared?
SQUARE = 16                 # px; frames are compared in squares of this size, about a third of a letter
SQUARES_APART = 3           # squares without new edges between two separate texts


class Sensitivity(NamedTuple):
    """How weak the edges of letters may be."""
    edge: int               # difference of brightness (0 to 255) that counts as an edge
    letter: int             # mean strength of the new edges in a square that has a piece of a letter in it


USUAL = Sensitivity(edge=15, letter=10)
FAINT = Sensitivity(edge=10, letter=5)          # for pale or half-transparent letters; more frames get read

# Is this text in the frame?
VISIBLE = 0.35              # the text counts as visible when this part of its edges is there: early in a fade
LETTER_VISIBLE = 0.25       # the same for the weakest letter; a changed letter means another text
STRONG = 0.3                # edges weaker than this part of the strongest ones belong to the background
ENOUGH_LETTERS = 0.6        # blocks with less than this part of the average edges are left out as too noisy
MARGIN = 2                  # px around the box
BLINK = 2                   # frames; a flash of light may hide the letters for a moment


# ---------------------------------------------------------------- where has a text appeared?

def edges_of(gray: np.ndarray) -> np.ndarray:
    """Differences of brightness two pixels apart. A soft background gives almost nothing, letters a lot."""
    signed = gray.astype(np.int16)
    return signed[:, 2:] - signed[:, :-2]


def new_letters(edges: np.ndarray, before: np.ndarray | None, later: np.ndarray,
                least: Sensitivity = USUAL) -> np.ndarray:
    """Which squares have edges that were not there before (None = nothing was) and have not moved a moment
    later?"""
    strength = np.abs(edges)
    is_new = before is None or np.abs(edges - before) > strength / 2
    stands_still = np.abs(edges - later) < strength / 2
    letters = np.where((strength > least.edge) & is_new & stands_still, strength, 0)
    height, width = (size // SQUARE for size in edges.shape)
    squares = letters[:height * SQUARE, :width * SQUARE].reshape(height, SQUARE, width, SQUARE)
    return squares.mean((1, 3)) > least.letter


def unexplained(squares: np.ndarray, known: list[Box]) -> list[Box]:
    """Boxes around new letters outside the known texts: something the reader may have overlooked."""
    left_over = squares.copy()
    for left, top, right, bottom in known:
        left_over[max(0, int(top // SQUARE)):int(bottom // SQUARE) + 1,
                  max(0, int(left // SQUARE)):int(right // SQUARE) + 1] = False
    columns = np.flatnonzero(left_over.any(0))
    boxes = []
    for group in np.split(columns, np.flatnonzero(np.diff(columns) > SQUARES_APART) + 1):
        if len(group) >= 2:
            left, right = int(group[0]), int(group[-1]) + 1
            rows = np.flatnonzero(left_over[:, left:right].any(1))
            top, bottom = int(rows[0]), int(rows[-1]) + 1
            if bottom - top >= 2:
                boxes.append((left * SQUARE, top * SQUARE, right * SQUARE, bottom * SQUARE))
    return boxes


# ---------------------------------------------------------------- is this text in the frame?

class EdgePattern:
    """The edges of one line of text, learnt from the frames in which it was read."""

    def __init__(self, box: Box, frame: np.ndarray):
        height, width = frame.shape
        self.left, self.right = max(0, int(box[0]) - MARGIN), min(width, int(box[2]) + MARGIN + 1)
        self.top, self.bottom = max(0, int(box[1]) - MARGIN), min(height, int(box[3]) + MARGIN + 1)
        self.sum = self._edges(frame)
        self.count = 1
        self._prepare()

    def learn(self, frame: np.ndarray) -> None:
        """One more frame with the text; the moving background averages out."""
        self.sum += self._edges(frame)
        self.count += 1
        self._prepare()

    def shows(self, frame: np.ndarray) -> bool:
        """Whether the same text is in this frame."""
        overall, weakest = self.presence(frame)
        return overall >= VISIBLE and weakest >= LETTER_VISIBLE

    def follow(self, frames: Sequence[np.ndarray], number: int, step: int) -> int:
        """Go from frame `number`, where the text is, forward (step 1) or back (step -1), and return the
        number of the last frame that shows it. It may be hidden for a moment."""
        last = number
        while 0 <= number + step < len(frames) and abs(number - last) <= BLINK:
            number += step
            if self.shows(frames[number]):
                last = number
        return last

    def presence(self, frame: np.ndarray) -> tuple[float, float]:
        """How much of the text is there, overall and at its weakest letter: 1 = all, about 0 = nothing."""
        found = np.add.reduceat((self._edges(frame) * self.letters).sum((0, 1)), self.block_starts)
        overall = found.sum() / self.block_strength.sum()
        counted = self.block_strength >= ENOUGH_LETTERS * self.block_strength.mean()
        return float(overall), float((found[counted] / self.block_strength[counted]).min())

    def _edges(self, frame: np.ndarray) -> np.ndarray:
        """Edges across and down, because some letters have strokes in one direction only."""
        part = frame[self.top:self.bottom, self.left:self.right].astype(np.float32)
        edges = np.zeros((2, *part.shape), np.float32)
        edges[0, :, 1:-1] = part[:, 2:] - part[:, :-2]
        edges[1, 1:-1] = part[2:] - part[:-2]
        return edges

    def _prepare(self) -> None:
        """Keep the strong edges; divide the line into blocks as wide as it is high (one or two letters)."""
        mean = self.sum / self.count
        strength = np.abs(mean)
        self.letters = np.where(strength >= STRONG * np.percentile(strength, 99.5), mean, 0.0)
        width = self.right - self.left
        blocks = max(1, round(width / (self.bottom - self.top)))
        self.block_starts = np.linspace(0, width, blocks, endpoint=False).astype(int)
        by_column = (self.letters ** 2).sum((0, 1))
        self.block_strength = np.maximum(np.add.reduceat(by_column, self.block_starts), 1e-6)
