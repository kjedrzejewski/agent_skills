"""passages.py -- the parts that two films have in common, found by following the shifts between them.

  possible_shifts(matches)                      the shifts at which pieces of B were found in A
  follow_shifts(pattern_a, pattern_b, shifts)   -> [Passage]: from where to where each shift holds

The shift is the time in A minus the time in B. As long as two releases run together it stays the same; where
one of them has something more, it jumps. For every moment of B the most credible shift is chosen, and
changing it has a price, so that a chance likeness of a few moments does not count.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .patterns import STEP, Match, moving_average

LIKE = 0.55                         # likeness of a piece found in the right place; elsewhere it is below 0.45
SAME_SHIFT = 0.06                   # seconds; smaller differences are errors of measurement
MOST_SHIFTS = 40

NEARBY = 0.3                        # seconds around a moment that are compared together
UNRELATED = 0.35                    # likeness that two unrelated moments reach by chance
SURE = 0.65                         # more likeness than this proves nothing more
CHANGE = 25                         # price of another shift, in moments (half a second) of perfect likeness
NEARLY = 0.8                        # a neighbouring shift that explains this much of a stretch is preferred

EDGE = 3.0                          # seconds; a passage that ends so close to the end of a film ends with it
SEAM = 2.0                          # seconds that may remain unexplained between two passages
WORTH_NOTING = 1.0                  # seconds; shorter differences inside a passage are not listed


@dataclass
class Passage:
    """A part that both films have, in seconds of A. `shift` = time in A − time in B, on the clock of A."""
    start: float
    end: float
    shift: float
    different: list[tuple[float, float]] = field(default_factory=list)      # stretches where nothing is alike


# ---------------------------------------------------------------- which shifts are possible

def possible_shifts(matches: list[Match]) -> list[float]:
    """Shifts at which one piece was found clearly, or several pieces less clearly."""
    groups: list[list[Match]] = []
    for match in sorted(matches, key=lambda match: match.shift):
        if groups and match.shift - groups[-1][-1].shift < SAME_SHIFT:
            groups[-1].append(match)
        else:
            groups.append([match])
    good = [group for group in groups if len(group) >= 3 or max(m.likeness for m in group) > LIKE]
    good.sort(key=lambda group: -sum(match.likeness for match in group))
    return [float(np.average([m.shift for m in group], weights=[m.likeness for m in group]))
            for group in good[:MOST_SHIFTS]]


def likeness_along(pattern_a: np.ndarray, pattern_b: np.ndarray, shift: float, nearby: float) -> np.ndarray:
    """For every moment of B: how much it resembles the moment of A that is `shift` seconds later.

    `nearby` = seconds around both moments that are compared together."""
    places = np.arange(len(pattern_b)) + round(shift / STEP)
    inside = (places >= 0) & (places < len(pattern_a))
    a, b = pattern_a[np.clip(places, 0, len(pattern_a) - 1)], pattern_b
    products = np.stack([(a * b).sum(1), (a ** 2).sum(1), (b ** 2).sum(1)], axis=1)
    common, of_a, of_b = moving_average(products, round(nearby / STEP) | 1).T
    strength = np.sqrt(np.maximum(of_a * of_b, 0))
    likeness = common / (strength + 0.05 * np.median(strength) + 1e-9)      # silence resembles nothing
    return np.where(inside, likeness, -1.0)


# ---------------------------------------------------------------- the path through the shifts

def best_path(evidence: np.ndarray) -> np.ndarray:
    """The most credible column of `evidence` for every row, when changing the column costs CHANGE."""
    moments, choices = evidence.shape
    total, came_from = np.zeros(choices), np.zeros((moments, choices), np.int16)
    numbers = np.arange(choices)
    for t in range(moments):
        best = int(total.argmax())
        stays = total >= total[best] - CHANGE
        came_from[t] = np.where(stays, numbers, best)
        total = np.where(stays, total, total[best] - CHANGE) + evidence[t]
    path = np.zeros(moments, int)
    state = int(total.argmax())
    for t in range(moments - 1, -1, -1):
        path[t] = state
        state = came_from[t, state]
    return path


def stretches_of(path: np.ndarray) -> list[tuple[int, int]]:
    """Unbroken stretches with the same value, as (first, one after the last)."""
    edges = [0, *(np.flatnonzero(np.diff(path)) + 1).tolist(), len(path)]
    return list(zip(edges, edges[1:]))


def prefer_neighbours(path: np.ndarray, evidence: np.ndarray) -> np.ndarray:
    """A song that A has in two places fits both. Then the shift before it or after it is the right one."""
    for first, after in sorted(stretches_of(path), key=lambda stretch: stretch[1] - stretch[0]):
        explained = evidence[first:after, path[first]].mean()
        before, behind = path[:first][path[:first] > 0], path[after:][path[after:] > 0]
        neighbours = [*before[-1:], *behind[:1]]
        other = max(neighbours, key=lambda column: evidence[first:after, column].mean(), default=0)
        if path[first] and other and evidence[first:after, other].mean() > NEARLY * explained:
            path[first:after] = other
    return path


def follow_shifts(pattern_a: np.ndarray, pattern_b: np.ndarray, shifts: list[float]) -> list[Passage]:
    """Divide B into passages with one shift each; what resembles nothing in A is left out."""
    evidence = np.zeros((len(pattern_b), len(shifts) + 1), np.float32)          # column 0: resembles nothing
    for column, shift in enumerate(shifts, 1):
        likeness = likeness_along(pattern_a, pattern_b, shift, NEARBY)
        evidence[:, column] = np.minimum(likeness, SURE) - UNRELATED
    path = prefer_neighbours(best_path(evidence), evidence)
    passages = []
    for first, after in stretches_of(path):
        if path[first]:
            shift = shifts[path[first] - 1]
            passages.append(Passage(first * STEP + shift, after * STEP + shift, shift))
    passages = join_equal_shifts(use_once(passages))
    sharpen_edges(pattern_a, pattern_b, passages)
    return passages


# ---------------------------------------------------------------- tidying

def use_once(passages: list[Passage]) -> list[Passage]:
    """Every moment of A counts once: a passage that repeats a part of a longer one is an extra of B."""
    kept: list[Passage] = []
    for p in sorted(passages, key=lambda p: p.start - p.end):
        if all(min(p.end, k.end) - max(p.start, k.start) < 0.5 * (p.end - p.start) for k in kept):
            kept.append(p)
    return [p for p in passages if p in kept]


def join_equal_shifts(passages: list[Passage]) -> list[Passage]:
    """The same shift before and after a gap means that the time went on, only the content was different."""
    joined: list[Passage] = []
    for passage in passages:
        last = joined[-1] if joined else None
        if last and abs(last.shift - passage.shift) < SAME_SHIFT:
            if passage.start - last.end > WORTH_NOTING:
                last.different.append((last.end, passage.start))
            last.end = passage.end
        else:
            joined.append(passage)
    return joined


def sharpen_edges(pattern_a: np.ndarray, pattern_b: np.ndarray, passages: list[Passage]) -> None:
    """Move the ends of the passages to the best place nearby, judging every moment on its own.

    At its end a passage gives way either to the next one, or to something that is much less alike than the
    passage itself. An end close to the beginning or the end of a film is moved right there: silence is easily
    missed."""
    alike = [likeness_along(pattern_a, pattern_b, p.shift, 0) for p in passages]
    rows = [(round((p.start - p.shift) / STEP), round((p.end - p.shift) / STEP)) for p in passages]
    reach, near = round(2 * NEARBY / STEP), round(EDGE / STEP)

    def best_place(place: int, before: np.ndarray, after: np.ndarray) -> int:
        """Where `before` stops being more alike than `after`."""
        first = max(0, place - reach)
        gain = np.cumsum(before[first:place + reach] - after[first:place + reach])
        return first + int(np.append(0, gain).argmax())

    for i, (passage, (start, end)) in enumerate(zip(passages, rows)):
        nothing = np.full(len(pattern_b), 0.6 * np.median(alike[i][start:end]))
        offset = round(passage.shift / STEP)
        first_common, last_common = max(0, -offset), min(len(pattern_b), len(pattern_a) - offset)
        if i > 0 and rows[i - 1][1] == start:                       # it begins where the one before it ends
            start = round((passages[i - 1].end - passages[i - 1].shift) / STEP)
        elif start - first_common <= near:
            start = first_common
        else:
            start = best_place(start, nothing, alike[i])
        if last_common - end <= near:
            end = last_common
        else:
            touches_next = i + 1 < len(passages) and rows[i + 1][0] == end
            end = best_place(end, alike[i], alike[i + 1] if touches_next else nothing)
        passage.start, passage.end = start * STEP + passage.shift, end * STEP + passage.shift


def close_seams(passages: list[Passage]) -> None:
    """Between two passages one film has something more, while the other one goes on without a break.

    What is left over in both is a silence that nobody could place, or a small overlap: it is divided."""
    for before, after in zip(passages, passages[1:]):
        gap_in_a = after.start - before.end
        gap_in_b = gap_in_a - (after.shift - before.shift)
        left_over = min(gap_in_a, gap_in_b)
        if abs(left_over) < SEAM:
            before.end += left_over / 2
            after.start -= left_over / 2
