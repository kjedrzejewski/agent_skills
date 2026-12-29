"""strips.py -- the regions in which text is looked for, and the one pass through the film that finds it."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from common.media import Video, frames, video_info
from common.system import Progress

from .found import Found, Seen, to_png
from .on_black import BlackFinder
from .over_film import FilmFinder
from .pattern import FAINT, USUAL
from .sampling import pictures_from
from .work import Journal, read_ahead

Region = tuple[int, int, int, int]          # x, y, width, height in pixels of the film

# Size of the pictures the work is done on
LARGEST_WIDTH = 1920        # px; a larger film is reduced to it: the same readings, several times faster
SMALLEST_WIDTH = 1280       # px; a smaller film is enlarged to at least this: readers fail on tiny letters
GAP = 0.057                 # part of the picture's width; a wider gap in a line separates two texts

# Does the text lie on plain black?
SURVEYED = 24               # pictures looked at
BLACK = 10                  # brightness of plain black (0 to 255) with the noise of compression
FILM_ROW = 20               # a row of pixels with a higher median belongs to the film, not to the bar
LEAK = 3                    # rows left out next to the film: compression lets it leak into the bar
LETTERS = 60                # letters on black are brighter than this

# The pass through the film
BATCH_SECONDS = 8           # frames over the film are examined in batches of this length
MEMORY = 250e6              # bytes for the frames of a batch, and for those decoded ahead
SAVE_EVERY = 250            # frames between two entries in the journal


class View:
    """The part of the picture that is decoded: a rectangle around all regions, at the working size."""

    def __init__(self, video: Video, regions: list[Region]):
        self.video = video
        larger = video.width > LARGEST_WIDTH
        self.scale = LARGEST_WIDTH / video.width if larger else math.ceil(SMALLEST_WIDTH / video.width)
        self.x, self.y = min(x for x, _, _, _ in regions), min(y for _, y, _, _ in regions)
        width = max(x + width for x, _, width, _ in regions) - self.x
        height = max(y + height for _, y, _, height in regions) - self.y
        self.region = (self.x, self.y, width, height)
        self.size = (max(2, round(width * self.scale)), max(2, round(height * self.scale)))


class Strip:
    """One region inside the decoded picture (in its pixels), and the finder that looks for text there."""

    def __init__(self, region: Region, view: View):
        x, y, width, height = region
        self.view = view
        self.left, self.top = round((x - view.x) * view.scale), round((y - view.y) * view.scale)
        self.right = min(view.size[0], self.left + round(width * view.scale))
        self.bottom = min(view.size[1], self.top + round(height * view.scale))
        self.on_black = False
        self.finder: BlackFinder | FilmFinder | None = None

    def choose_mode(self, mode: str, pictures: list[np.ndarray]) -> None:
        """Does the text lie on plain black? If so, rows that belong to the film are left out.

        The median of a row stays black even where a subtitle stands: letters cover less than half of it."""
        rows = np.median([self.cut_from(picture) for picture in pictures], axis=2)      # picture × row
        black = np.flatnonzero((rows > FILM_ROW).mean(0) < 0.05)
        looks_black = len(black) > rows.shape[1] / 2 and (rows[:, black] <= BLACK).mean() > 0.95
        self.on_black = mode == "bar" or (mode == "auto" and bool(looks_black))
        if self.on_black and len(black):
            self.top, self.bottom = self.top + int(black[0]), self.top + int(black[-1]) + 1
            self.top += LEAK * self._film_above()
            self.bottom -= LEAK * self._film_below()

    def _film_above(self) -> bool:
        return self.view.y + self.top / self.view.scale > 0

    def _film_below(self) -> bool:
        return self.view.y + self.bottom / self.view.scale < self.view.video.height - 1

    def prepare(self, ocr, samples_per_second: float, faint: bool = False) -> None:
        """Set up the finder. On black no reader is needed, so `ocr` may be None there."""
        fps = float(self.view.video.fps)
        gap = GAP * self.view.video.width * self.view.scale
        if self.on_black:
            self.finder = BlackFinder(LETTERS, gap, self._film_above(), self._film_below())
            return
        frame_bytes = (self.bottom - self.top) * (self.right - self.left)
        batch = max(10, min(int(BATCH_SECONDS * fps), int(MEMORY / frame_bytes)))
        self.finder = FilmFinder(ocr, samples_per_second, fps, gap, batch, FAINT if faint else USUAL)

    def cut_from(self, picture: np.ndarray) -> np.ndarray:
        return picture[self.top:self.bottom, self.left:self.right]

    def as_found(self, seen: Seen, times: list[float]) -> Found:
        """From frames and pixels to seconds and percent of the whole picture."""
        view, video = self.view, self.view.video
        left, top, right, bottom = seen.box
        x0, x1 = (view.x + (self.left + x) / view.scale for x in (left, right))
        y0, y1 = (view.y + (self.top + y) / view.scale for y in (top, bottom))
        box = (x0 / video.width, y0 / video.height, x1 / video.width, y1 / video.height)
        return Found(start=round(times[seen.start], 3), end=round(times[seen.end], 3),
                     box=tuple(round(100 * value, 1) for value in box), picture=to_png(seen.picture),
                     text=seen.text, confidence=seen.confidence,
                     cut=bool(left <= 2 or right >= self.right - self.left - 2), unread=seen.unread)


def make_strips(path: Path, regions: list[Region], mode: str, start: float, end: float) -> list[Strip]:
    """The regions, each with its mode found out by a look at pictures from the whole stretch."""
    view = View(video_info(path), regions)
    pictures = pictures_from(path, SURVEYED, start, end, view.region, view.size, "gray")
    strips = [Strip(region, view) for region in regions]
    for strip in strips:
        strip.choose_mode(mode, pictures)
    return strips


def find_subtitles(path: Path, strips: list[Strip], ocr, samples_per_second: float, start: float, end: float,
                   journal: Journal, faint: bool = False) -> list[Found]:
    """One pass through the film. Finished subtitles go to the journal, so an interruption costs little."""
    view = strips[0].view
    for strip in strips:
        strip.prepare(ocr, samples_per_second, faint)
    only_black = all(strip.on_black for strip in strips)
    frame_time = float(1 / view.video.fps)
    # Limits a little before the frames they mean, so that rounding cannot add or drop a frame.
    begin = start if journal.position is None else max(start, journal.position - frame_time / 4)
    pictures = frames(path, begin, end - frame_time / 4, region=view.region, size=view.size,
                      pix_fmt="gray" if only_black else "rgb24")
    picture_bytes = view.size[0] * view.size[1] * (1 if only_black else 3)
    times: list[float] = []
    new: list[Found] = []
    progress = Progress("looking for subtitles", end - start)

    def save(position: float) -> None:
        journal.save([found.as_json() for found in new], position)
        new.clear()

    for number, (time, picture) in enumerate(read_ahead(pictures, min(300, int(MEMORY / picture_bytes)))):
        times.append(time)
        for strip in strips:
            part = strip.cut_from(picture)
            if strip.on_black and part.ndim == 3:
                part = part[..., 1]
            new += [strip.as_found(seen, times) for seen in strip.finder.feed(number, time, part)]
        if number % SAVE_EVERY == SAVE_EVERY - 1:
            oldest = min(strip.finder.oldest for strip in strips)
            save(times[oldest] if oldest < len(times) else time + frame_time)
        progress.update(time - start)
    if times:
        times.append(times[-1] + frame_time)
        for strip in strips:
            new += [strip.as_found(seen, times) for seen in strip.finder.finish()]
        save(end)
    return [Found.from_json(entry) for entry in journal.entries]
