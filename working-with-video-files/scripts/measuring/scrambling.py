"""scrambling.py -- is the picture of a film cut into equal pieces and put in another order?

  find_scrambling(film)        -> Scrambling, or None when there are too few hard cuts to tell
  reversed_block(scrambling)   how many pieces run backwards at a time

Some copies on the internet are changed like this to get past automatic recognition, while the sound stays as
it was. It shows in two ways. Hard cuts come at perfectly regular times, at every joint between two pieces.
And the last picture before a joint goes on not after it but at the beginning of another piece. Rhythmic
editing has the first sign, a conversation filmed by two cameras a little of the second one; both together
mean a scrambled picture.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np

from common.media import video_info

from .shots import Measured, find_cuts, measure_film

EXAMINED = 900.0                    # seconds of the film; whoever scrambles a film does it from the start
SHORTEST_PIECE, LONGEST_PIECE = 0.8, 20.0       # seconds
FEWEST_CUTS = 12
MOST_APART = 16                     # pieces; how far away the continuation is looked for
SCRAMBLED = 0.3                     # part of the joints after which the picture goes on in another piece


@dataclass
class Scrambling:
    """What the regular places of a film look like."""
    piece: float                    # length of a piece in seconds
    joints: int                     # places where one piece ends and the next one begins
    cuts: int                       # joints with a hard cut
    elsewhere: int                  # joints after which the picture goes on in another piece, not the next
    steps: Counter                  # how many pieces away it goes on

    @property
    def found(self) -> bool:
        return self.elsewhere >= max(4, SCRAMBLED * self.joints)


def find_scrambling(path: str) -> Scrambling | None:
    """Look for the most regular cuts, then for continuations of the pieces between them."""
    fps = float(video_info(path).fps)
    measured = measure_film(path, EXAMINED)
    cuts = measured.times[find_cuts(measured, fps)]
    if len(cuts) < FEWEST_CUTS:
        measured = measure_film(path)
        cuts = measured.times[find_cuts(measured, fps)]
    if len(cuts) < FEWEST_CUTS:
        return None
    piece, first = most_regular(cuts)
    joints = np.arange(first, measured.times[-1], piece)
    joints = joints[joints > piece / 2]
    distance = np.abs(cuts[:, None] - joints)
    at_cut = distance.min(0) < 1.5 / fps
    exact = np.where(at_cut, cuts[distance.argmin(0)], joints)
    steps = continuations(measured, np.searchsorted(measured.times, exact - 0.25 / fps))
    return Scrambling(piece, len(joints), int(at_cut.sum()), sum(steps.values()), steps)


def most_regular(times: np.ndarray) -> tuple[float, float]:
    """(period, first time) of the regularity that fits most of the times, however weak it is."""
    marks = np.zeros(int(times[-1] / 0.01) + 2)
    marks[np.round(times / 0.01).astype(int)] = 1
    size = 8 * 2 ** int(np.ceil(np.log2(len(marks))))           # longer than needed: finer steps of frequency
    waves = np.fft.rfft(marks, size)
    frequency = np.arange(len(waves)) / (size * 0.01)
    allowed = (frequency > 1 / LONGEST_PIECE) & (frequency < 1 / SHORTEST_PIECE)
    strength = np.where(allowed, np.abs(waves), 0)
    # What repeats every 2 s fits 2, 3, 4 times this frequency as well; the lowest one is the real one.
    best = int(np.flatnonzero(strength > 0.75 * strength.max())[0])
    best += int(strength[best:best + 9].argmax())
    period = 1 / float(frequency[best])
    return period, float(-np.angle(waves[best]) / (2 * np.pi) % 1 * period)


def continuations(measured: Measured, joints: np.ndarray) -> Counter:
    """For the joints (frame numbers) after which the picture does not go on: how many pieces away it does.

    The last picture of a piece is compared with the first pictures of the pieces around it. It goes on where
    the difference is no larger than between two neighbouring frames."""
    pictures = measured.tiny.reshape(len(measured.tiny), -1).astype(np.float32)

    def difference(first: np.ndarray, second: np.ndarray) -> np.ndarray:
        return np.sqrt(((first - second) ** 2).mean(-1))

    beginnings = pictures[np.append(0, joints)]
    steps: Counter = Counter()
    for piece, joint in enumerate(joints):
        others = [j for j in range(max(0, piece - MOST_APART), min(len(joints), piece + MOST_APART) + 1)
                  if j != piece]
        found = dict(zip(others, difference(beginnings[others], pictures[joint - 1])))
        best = min(others, key=found.get)
        motion = difference(pictures[joint - 2], pictures[joint - 1])
        if best != piece + 1 and found[best] < min(0.5 * found[piece + 1], 3 * motion + 2):
            steps[best - piece] += 1
    return steps


def reversed_block(scrambling: Scrambling) -> int:
    """How many pieces a block has when every block runs backwards; 0 when the order is another one.

    In blocks shown as 4 3 2 1, 8 7 6 5 piece 3 goes on in 4, one place earlier, and 4 goes on in 5, which is
    the last one of the next block, seven places later."""
    common = sorted(step for step, _ in scrambling.steps.most_common(2))
    is_reversed = len(common) == 2 and common[0] == -1 and common[1] % 2 == 1
    return (common[1] + 1) // 2 if is_reversed else 0
