"""over_film.py -- finds subtitles drawn over the moving film.

A few times per second a frame is compared with the last one that was read. Where edges have appeared
that do not move, there may be a new text, so the frame is read (OCR); that says what is written and
roughly when. The edges of the letters then say from which frame to which. All this happens in one pass
through the film: the last seconds of frames stay in memory, so the limits of a text can be found as
soon as it has been read."""
from __future__ import annotations

import functools
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from .found import Seen
from .lines import Box, Line, around, lines_of, normal, vote
from .pattern import BLINK, EdgePattern, edges_of, new_letters, unexplained

STILL_SECONDS = 0.1         # letters must not move within this time; no subtitle is that short
READ_IN_A_ROW = 3           # samples read after something new has appeared, so that the readings can vote
KEPT_SECONDS = 2.0          # how far back from its first reading the beginning of a text is searched
TOGETHER = 0.2              # s; lines that appear and vanish this close to each other are one subtitle
AVERAGED = 40               # frames after which the average of a text does not get any better


class Frame(NamedTuple):
    time: float
    gray: np.ndarray
    colour: np.ndarray | None                   # only in the samples, which may be read


class LiveLine:
    """A line of text from its first reading until it leaves the screen."""

    def __init__(self, number: int, line: Line, frame: Frame):
        self.first_seen = self.last_seen = number       # numbers of frames in which it certainly is
        self.start: int | None = None                   # number of its first frame, once that is known
        self.readings = [line]
        self.pattern = EdgePattern(line.box, frame.gray)
        self.sum = frame.colour.astype(np.uint32)       # of whole strips: a later reading may be wider
        self.count = 1

    @property
    def box(self) -> Box:
        return around([reading.box for reading in self.readings])

    def seen(self, number: int, frame: Frame) -> None:
        self.last_seen = number
        if self.count < AVERAGED:
            self.pattern.learn(frame.gray)
            self.sum += frame.colour
            self.count += 1


@dataclass
class Ended:
    """A line that has left the screen; `end` is the number of the first frame without it."""
    line: LiveLine
    end: int

    @functools.cached_property
    def text(self) -> str:
        return normal(vote(self.line.readings)[0])


class FilmFinder:
    """Follows the texts in a strip of the picture from frame to frame."""

    def __init__(self, ocr, samples_per_second: float, frames_per_second: float, gap: float, batch: int):
        self.ocr, self.per_second = ocr, samples_per_second
        self.gap, self.batch = gap, batch       # px between separate texts; frames examined at once
        self.together = round(TOGETHER * frames_per_second)
        self.still = max(1, round(STILL_SECONDS * frames_per_second))
        self.frames: list[Frame] = []
        self.dropped = 0                        # frames already forgotten = number of self.frames[0]
        self.waiting = 0                        # number of the first frame that was not examined yet
        self.next_sample: float | None = None
        self.last_read: np.ndarray | None = None        # edges of the frame that was read last
        self.to_read = 0                                # samples still to be read, whatever they show
        self.live: list[LiveLine] = []
        self.ended: list[Ended] = []

    def feed(self, number: int, time: float, strip: np.ndarray) -> list[Seen]:
        """Take the next frame (RGB); return the subtitles that are complete."""
        is_sample = self.next_sample is None or time >= self.next_sample - 1e-6
        if is_sample:
            self.next_sample = (int(time * self.per_second + 1e-6) + 1) / self.per_second
        green = strip[..., 1].copy()            # nearly the same as brightness, and free of charge
        self.frames.append(Frame(time, green, strip.copy() if is_sample else None))
        return self._examine() if number + 1 - self.waiting >= self.batch else []

    def finish(self) -> list[Seen]:
        return self._examine(end_of_film=True) if self.frames else []

    @property
    def oldest(self) -> int:
        """First frame of the oldest text that is not complete yet, or of the frames not examined."""
        starts = [line.start for line in [*self.live, *(ended.line for ended in self.ended)]]
        return min([self.waiting, *(start for start in starts if start is not None)])

    # ------------------------------------------------------------ one batch of frames

    def _examine(self, end_of_film: bool = False) -> list[Seen]:
        """Read the samples in the frames collected so far, and follow every text from sample to sample."""
        limit = self.dropped + len(self.frames)
        # The last frames of a batch wait, because judging them takes those that follow.
        stop = limit if end_of_film else limit - max(BLINK + 1, self.still)
        samples = [n for n in range(self.waiting, stop) if self._frame(n).colour is not None]
        lines = self._read(samples)
        for number in samples:
            self._follow(number, limit)
            for line in lines.get(number, []):
                self._place(line, number)
        for line in self.live[:]:
            self._find_start(line)
            if end_of_film:
                self._close(line, self._last_frame_with(line, limit - 1))
        self.waiting = stop
        self._forget_old_frames()
        return self._complete_texts()

    def _frame(self, number: int) -> Frame:
        return self.frames[number - self.dropped]

    def _read(self, samples: list[int]) -> dict[int, list[Line]]:
        """Lines of text in the samples, as far as it is worth reading them."""
        chosen = self._worth_reading(samples)
        answers = self.ocr.read([self._frame(number).colour for number in chosen])
        lines = {number: lines_of(readings, self.gap) for number, readings in zip(chosen, answers)}
        self._look_again(chosen, lines)
        return lines

    def _worth_reading(self, samples: list[int]) -> dict[int, np.ndarray]:
        """Samples that may show something new, each with the squares in which new letters appeared."""
        chosen = {}
        newest = self.dropped + len(self.frames) - 1
        for number in samples:
            edges = edges_of(self._frame(number).gray)
            later = edges_of(self._frame(min(number + self.still, newest)).gray)
            before = np.zeros_like(edges) if self.last_read is None else self.last_read
            squares = new_letters(edges, before, later)
            if squares.any():
                self.to_read = READ_IN_A_ROW
            if self.to_read:
                self.to_read -= 1
                self.last_read = edges
                chosen[number] = squares
        return chosen

    def _look_again(self, chosen: dict[int, np.ndarray], lines: dict[int, list[Line]]) -> None:
        """Readers overlook single letters in a wide strip. Where new letters stand and nothing was read,
        read a small cut-out as well, and add what it says to `lines`."""
        cuts = []                                       # (number of the frame, box of the cut-out)
        for number, squares in chosen.items():
            for left, top, right, bottom in unexplained(squares, [line.box for line in lines[number]]):
                room = bottom - top
                cuts.append((number, (max(0, left - room), max(0, top - room // 2),
                                      right + room, bottom + room // 2)))
        answers = self.ocr.read([self._frame(number).colour[top:bottom, left:right]
                                 for number, (left, top, right, bottom) in cuts])
        for (number, (left, top, _, _)), readings in zip(cuts, answers):
            for line in lines_of(readings, self.gap):
                if self.ocr.is_sure(line.confidence):
                    x0, y0, x1, y1 = line.box
                    box = (x0 + left, y0 + top, x1 + left, y1 + top)
                    lines[number].append(Line(line.text, line.confidence, box))

    def _follow(self, number: int, limit: int) -> None:
        """Which of the lines are still in this frame? The others have ended somewhere before it."""
        frame = self._frame(number)
        for line in self.live[:]:
            if line.pattern.shows(frame.gray):
                line.seen(number, frame)
            else:
                last = self._last_frame_with(line, min(number + BLINK, limit - 1))
                if last < number:
                    self._close(line, last)

    def _place(self, found: Line, number: int) -> None:
        """A reading belongs to the line that stands at its place; otherwise it begins a new line.

        The letters decide, not the text, because the same letters are sometimes read in two ways."""
        for line in self.live:
            if _same_place(line.box, found.box):
                line.readings.append(found)
                return
        self.live.append(LiveLine(number, found, self._frame(number)))

    # ------------------------------------------------------------ exact limits

    def _find_start(self, line: LiveLine) -> None:
        """Go back from the first reading as long as the letters are there."""
        if line.start is None:
            first = line.pattern.follow(self._grays(), line.first_seen - self.dropped, -1)
            line.start = self.dropped + first

    def _last_frame_with(self, line: LiveLine, limit: int) -> int:
        """Go forward from the last frame in which the line was seen, up to `limit`."""
        return self.dropped + line.pattern.follow(self._grays(limit), line.last_seen - self.dropped, 1)

    def _grays(self, limit: int | None = None) -> list[np.ndarray]:
        frames = self.frames if limit is None else self.frames[:limit - self.dropped + 1]
        return [frame.gray for frame in frames]

    def _close(self, line: LiveLine, last: int) -> None:
        self._find_start(line)
        self.live.remove(line)
        self.ended.append(Ended(line, last + 1))

    def _forget_old_frames(self) -> None:
        """Keep the last seconds: a text read in the next batch may have begun there."""
        newest = self._frame(self.waiting - 1).time
        while self.dropped < self.waiting - 1 and self.frames[0].time < newest - KEPT_SECONDS:
            self.frames.pop(0)
            self.dropped += 1

    # ------------------------------------------------------------ from lines to subtitles

    def _complete_texts(self) -> list[Seen]:
        """Subtitles whose lines have all left the screen."""
        self._join_interrupted()
        waiting = [e for e in self.ended if any(self._may_belong(e, line) for line in self.live)]
        complete = [e for e in self.ended if not any(e is other for other in waiting)]
        self.ended = waiting
        subtitles: list[list[Ended]] = []
        for ended in sorted(complete, key=lambda e: (e.line.box[1], e.line.start)):
            if any(self._is_part_of(ended, other) for other in complete):
                continue
            subtitle = next((s for s in subtitles if self._is_next_line(s[-1], ended)), None)
            if subtitle:
                subtitle.append(ended)
            else:
                subtitles.append([ended])
        return sorted(map(_as_seen, subtitles), key=lambda seen: seen.start)

    def _join_interrupted(self) -> None:
        """The same text again after a gap of a few frames is still the same subtitle."""
        joined: list[Ended] = []
        for ended in sorted(self.ended, key=lambda e: e.line.start):
            before = next((b for b in joined if 0 <= ended.line.start - b.end <= BLINK + 1
                           and b.text == ended.text and _same_place(b.line.box, ended.line.box)), None)
            if before:
                before.end = ended.end
                before.line.readings += ended.line.readings
            else:
                joined.append(ended)
        self.ended = joined

    def _may_belong(self, ended: Ended, line: LiveLine) -> bool:
        """A line still on the screen may be the other line of this subtitle, or the same text again."""
        began_together = abs(line.start - ended.line.start) <= self.together
        return began_together or 0 <= line.start - ended.end <= BLINK + 1

    def _is_next_line(self, upper: Ended, lower: Ended) -> bool:
        (left, top, right, bottom), (left2, top2, right2, bottom2) = upper.line.box, lower.line.box
        together = (abs(upper.line.start - lower.line.start) <= self.together
                    and abs(upper.end - lower.end) <= self.together)
        close = top2 - bottom < max(bottom - top, bottom2 - top2)
        return together and close and min(right, right2) > max(left, left2)

    def _is_part_of(self, ended: Ended, other: Ended) -> bool:
        """A piece of a line that was read separately once, although other readings have the whole line."""
        within = (ended.line.start >= other.line.start - self.together
                  and ended.end <= other.end + self.together)
        return (within and ended.text != other.text and ended.text in other.text
                and _same_place(ended.line.box, other.line.box))


def _same_place(a: Box, b: Box) -> bool:
    """The boxes share a good part of the smaller height and of the smaller width."""
    height = min(a[3], b[3]) - max(a[1], b[1])
    width = min(a[2], b[2]) - max(a[0], b[0])
    return height > 0.5 * min(a[3] - a[1], b[3] - b[1]) and width > 0.5 * min(a[2] - a[0], b[2] - b[0])


def _as_seen(subtitle: list[Ended]) -> Seen:
    lines = [ended.line for ended in subtitle]
    votes = [vote(line.readings) for line in lines]
    clearest = max(lines, key=lambda line: line.count)
    box = around([line.box for line in lines])
    return Seen(start=min(line.start for line in lines), end=max(ended.end for ended in subtitle), box=box,
                picture=_with_margin(clearest.sum / clearest.count, box, lines[0].readings[0].height),
                text="\n".join(text for text, _ in votes),
                confidence=min(confidence for _, confidence in votes))


def _with_margin(strip: np.ndarray, box: Box, height: float) -> np.ndarray:
    """The text cut out of the strip; readers want some room around it, but not the next line of text."""
    left, right = max(0, int(box[0] - height / 2)), int(box[2] + height / 2)
    top, bottom = max(0, int(box[1] - height / 4)), int(box[3] + height / 4)
    return strip[top:bottom, left:right].round().astype(np.uint8)
