"""agreement.py -- is the picture of two releases the same, and does it come at the same time as the sound?

  check_picture(a, b, comparison)      -> [Place]: a second of the picture compared in several places
  sort_places(places)                  the same picture, the same at another moment, another picture
  correct_shifts(comparison, places)   after a comparison by picture: shifts exact to a frame

Black bars are cut off first, because one release may have them and the other not.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from common.media import frames

from .alignment import Comparison
from .passages import Passage
from .pictures import decoders, pictures_at

PLACES = 12                         # in the whole film
SIZE = (96, 54)
MOMENTS = np.arange(0, 1, 0.2)      # seconds; the pictures compared in one place
LIT = 6                             # brightness above which a row does not belong to a black bar
FLAT = 3.0                          # brightness; with less contrast there is nothing to compare
SAME_PICTURE = 0.8                  # correlation; the same picture gives 0.95 and more, less in fog
NEAR, FAR = 0.6, 12.0               # seconds around the expected moment: first look, and when it is not there
SAME_LAG = 0.3                      # seconds; larger differences between places mean disorder
AS_GOOD = 0.01                      # differences of correlation that mean nothing


@dataclass
class Place:
    """The result of comparing the picture in one place."""
    passage: Passage
    time_a: float
    time_b: float                   # where the same picture is expected in B
    likeness: float                 # best correlation found around that moment
    lag: float                      # seconds by which the picture comes later in B than expected

    @property
    def recognised(self) -> bool:
        return self.likeness >= SAME_PICTURE


# ---------------------------------------------------------------- comparing pictures

def film_area(pictures: np.ndarray) -> tuple[slice, slice]:
    """Rows and columns without black bars."""
    def lit(brightness: np.ndarray) -> slice:
        rows = np.flatnonzero(np.median(brightness, axis=0) > LIT)
        return slice(rows[0], rows[-1] + 1) if len(rows) > len(brightness[0]) // 3 else slice(None)
    return lit(pictures.mean(2)), lit(pictures.mean(1))


def reduced(pictures: np.ndarray, area: tuple[slice, slice]) -> np.ndarray:
    """The film area of each picture as 16×9 averages, with average 0 and length 1; all 0 when it is empty."""
    inside = pictures[:, area[0], area[1]].astype(np.float32)
    rows = np.array_split(np.arange(inside.shape[1]), 9)
    columns = np.array_split(np.arange(inside.shape[2]), 16)
    small = np.stack([inside[:, r].mean(1) for r in rows], axis=1)
    small = np.stack([small[:, :, c].mean(2) for c in columns], axis=2).reshape(len(pictures), -1)
    small -= small.mean(1, keepdims=True)
    length = np.linalg.norm(small, axis=1, keepdims=True)
    return small / np.maximum(length, 1e-6) * (length > FLAT * small.shape[1] ** 0.5)


def look_around(a: str, b: str, result: Comparison, places: list[tuple[float, Passage]],
                reach: float) -> list[Place | None]:
    """Find each of the pictures in B, up to `reach` seconds from the expected moment.

    None = the picture of A is black or empty there, so it cannot be recognised."""
    times_a = [time + moment for time, _ in places for moment in MOMENTS]
    pictures_a = np.array([picture for _, picture in pictures_at(a, times_a, size=SIZE, pix_fmt="gray")])
    expected = [result.in_b(time, passage) for time, passage in places]

    def stretch_of_b(time: float) -> list[tuple]:
        return list(frames(b, max(0.0, time - reach - 0.2), time + reach + 1.2, size=SIZE, pix_fmt="gray"))
    with ThreadPoolExecutor(decoders(b)) as pool:
        stretches = list(pool.map(stretch_of_b, expected))
    pictures_b = [picture for stretch in stretches for _, picture in stretch]
    if not pictures_b:                          # the sound of B is longer than its picture
        return [None] * len(places)
    small_a = reduced(pictures_a, film_area(pictures_a)).reshape(len(places), len(MOMENTS), -1)
    area_b = film_area(np.array(pictures_b))
    found: list[Place | None] = []
    for (time, passage), time_b, seen, stretch in zip(places, expected, small_a, stretches):
        if not seen.any(axis=1).all() or not stretch:
            found.append(None)
            continue
        lag, likeness = best_lag(seen, stretch, area_b, time_b, result.speed, reach)
        found.append(Place(passage, time, time_b, likeness, lag))
    return found


def best_lag(seen: np.ndarray, stretch: list[tuple], area: tuple[slice, slice], time_b: float, speed: float,
             reach: float) -> tuple[float, float]:
    """(lag, likeness) at which the pictures of A are most like those of a stretch of B."""
    times = np.array([time for time, _ in stretch])
    table = seen @ reduced(np.array([picture for _, picture in stretch]), area).T
    lags = np.arange(-reach, reach + 0.01, 0.02)
    wanted = time_b + MOMENTS[:, None] / speed + lags
    visible = np.clip(np.searchsorted(times, wanted + 0.002) - 1, 0, len(times) - 1)
    likeness = np.take_along_axis(table, visible, axis=1).mean(0)
    good = np.flatnonzero(likeness > likeness.max() - AS_GOOD)      # in a still picture nearly every lag is
    best = good[np.abs(lags[good]).argmin()]                        # good, so the smallest one counts
    return float(lags[best]), float(likeness[best])


# ---------------------------------------------------------------- in the whole film

def places_to_check(result: Comparison) -> list[tuple[float, Passage]]:
    """Moments of A evenly spread over everything the films have in common."""
    usable = [(p.start + 1, p.end - 2, p) for p in result.passages if p.end - p.start > 4]
    total, chosen = sum(end - start for start, end, _ in usable), []
    for k in range(PLACES if usable else 0):
        rest = (k + 0.5) / PLACES * total
        for start, end, passage in usable:
            if rest <= end - start:
                chosen.append((start + rest, passage))
                break
            rest -= end - start
    return chosen


def check_picture(a: str, b: str, result: Comparison) -> list[Place]:
    """Compare the picture in several places; what is not there is looked for farther away."""
    places = places_to_check(result)
    checked = look_around(a, b, result, places, NEAR) if places else []
    lost = [i for i, place in enumerate(checked) if place and not place.recognised]
    if lost:
        for i, place in zip(lost, look_around(a, b, result, [places[i] for i in lost], FAR)):
            if place and place.recognised:
                checked[i] = place
    return [place for place in checked if place]


def sort_places(places: list[Place]) -> tuple[list[Place], list[Place], list[Place], float]:
    """(the same picture at the usual lag, the same one at another lag, another picture; the usual lag)."""
    recognised = [place for place in places if place.recognised]
    lag = round(float(np.median([place.lag for place in recognised])), 2) if recognised else 0.0
    same = [place for place in recognised if abs(place.lag - lag) <= SAME_LAG]
    return same, [p for p in recognised if p not in same], [p for p in places if not p.recognised], lag


def correct_shifts(result: Comparison, places: list[Place]) -> None:
    """After a comparison by picture, the pictures themselves show each shift exact to a frame."""
    for passage in result.passages:
        here = [place for place in places if place.passage is passage and place.recognised]
        lag = float(np.median([place.lag for place in here])) if here else 0.0
        passage.shift -= lag * result.speed
        for place in here:
            place.time_b, place.lag = place.time_b + lag, place.lag - lag
    result.stay_inside()
