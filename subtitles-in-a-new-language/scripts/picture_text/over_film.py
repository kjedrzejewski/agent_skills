"""over_film.py -- finds subtitles drawn over the moving film.

A few times per second a frame is compared with the last one that was read and with the sample before it. Where
edges have appeared that do not move, there may be a new text, so the frame is read (OCR); that says what is
written and roughly when. The edges of the letters then say from which frame to which. All this happens in one
pass through the film: the last seconds of frames stay in memory, so the limits of a text can be found as soon
as it has been read. New letters that the reader does not recognise are followed in the same way and reported as
unread, because a text that nobody can read must not vanish without a word."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple

import numpy as np

from .found import Seen, enlarge
from .lines import Box, Line, around, lines_of, normal, similarity, vote
from .pattern import BLINK, USUAL, EdgePattern, Sensitivity, edges_of, new_letters, unexplained

STILL_SECONDS = 0.1         # letters must not move within this time; no subtitle is that short
READ_IN_A_ROW = 3           # samples read after something new has appeared, so that the readings can vote
KEPT_SECONDS = 2.0          # how far back from its first reading the beginning of a text is searched
TOGETHER = 0.2              # s; lines that appear and vanish this close to each other are one subtitle
AVERAGED = 40               # frames after which the average of a text does not get any better
CLOSER = 2                  # a cut-out is enlarged this many times for the second look
ALIKE = 0.5                 # two readings of one place at one time are the same text when they agree to this degree
UNREAD = 0.5                # s; unread letters that vanish sooner are a pattern of the film


class Frame(NamedTuple):
    time: float
    gray: np.ndarray
    colour: np.ndarray | None                   # only in the samples, which may be read


class LiveLine:
    """A line of text from its first reading until it leaves the screen. Without text, it stands for letters
    that the reader did not recognise."""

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

    @property
    def unread(self) -> bool:
        return not self.readings[0].text

    def seen(self, number: int, frame: Frame) -> None:
        self.last_seen = number
        if self.count < AVERAGED:
            self.pattern.learn(frame.gray)
            self.sum += frame.colour
            self.count += 1


@dataclass
class Ended:
    """A line that has left the screen."""
    line: LiveLine
    end: int                        # number of the first frame without it
    text: str = field(init=False)   # letters and digits alone, for comparing

    def __post_init__(self) -> None:
        self.text = normal(vote(self.line.readings)[0])

    @property
    def length(self) -> int:
        return self.end - self.line.start

    def join(self, other: "Ended") -> None:
        """What was followed as another line has turned out to be this one. A piece of the text says nothing
        that the fuller reading does not say, so its readings have no vote."""
        if self.text != other.text and self.text in other.text:
            self.line.readings = other.line.readings
        elif self.text == other.text or other.text not in self.text:
            self.line.readings += other.line.readings
        self.line.sum += other.line.sum
        self.line.count += other.line.count
        self.end = max(self.end, other.end)
        self.text = normal(vote(self.line.readings)[0])


class FilmFinder:
    """Follows the texts in a strip of the picture from frame to frame."""

    def __init__(self, ocr, samples_per_second: float, frames_per_second: float, gap: float, batch: int,
                 sensitivity: Sensitivity = USUAL):
        self.ocr, self.per_second, self.sensitivity = ocr, samples_per_second, sensitivity
        self.gap, self.batch = gap, batch       # px between separate texts; frames examined at once
        self.together = round(TOGETHER * frames_per_second)
        self.unread_frames = round(UNREAD * frames_per_second)
        self.still = max(1, round(STILL_SECONDS * frames_per_second))
        self.frames: list[Frame] = []
        self.dropped = 0                        # frames already forgotten = number of self.frames[0]
        self.waiting = 0                        # number of the first frame that was not examined yet
        self.next_sample: float | None = None
        self.last_read: np.ndarray | None = None        # edges of the frame that was read last...
        self.previous: np.ndarray | None = None         # ...and of the last sample, read or not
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
        """Samples that may show something new, each with the squares in which new letters appeared.

        New means: not in the frame that was read last, or not in the sample before this one. The second is for
        words that come back at the same place after a gap ("No." and again "No.")."""
        chosen = {}
        newest = self.dropped + len(self.frames) - 1
        for number in samples:
            edges = edges_of(self._frame(number).gray)
            later = edges_of(self._frame(min(number + self.still, newest)).gray)
            squares = new_letters(edges, self.last_read, later, self.sensitivity)
            if self.previous is not self.last_read:
                squares |= new_letters(edges, self.previous, later, self.sensitivity)
            self.previous = edges
            if squares.any():
                self.to_read = READ_IN_A_ROW
            if self.to_read:
                self.to_read -= 1
                self.last_read = edges
                chosen[number] = squares
        return chosen

    def _look_again(self, chosen: dict[int, np.ndarray], lines: dict[int, list[Line]]) -> None:
        """Readers overlook short texts in a wide strip. Where new letters stand and nothing was read, read a
        small cut-out as well, enlarged, and add what it says to `lines`: a line without text if nobody can
        read it."""
        places = [(number, box) for number, squares in chosen.items()
                  for box in unexplained(squares, [line.box for line in lines[number]])]
        cuts, corners = [], []
        for number, (left, top, right, bottom) in places:
            room = bottom - top
            x, y = max(0, left - room), max(0, top - room // 2)
            strip = self._frame(number).colour
            cuts.append(enlarge(strip[y:bottom + room // 2, x:right + room], CLOSER))
            corners.append((x, y))
        for (number, box), (x, y), readings in zip(places, corners, self.ocr.read(cuts)):
            sure = [line for line in lines_of(readings, self.gap * CLOSER) if self.ocr.is_sure(line.confidence)]
            for line in sure:
                x0, y0, x1, y1 = (value / CLOSER for value in line.box)
                lines[number].append(Line(line.text, line.confidence, (x0 + x, y0 + y, x1 + x, y1 + y)))
            if not sure:
                lines[number].append(Line("", 0.0, box))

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
        here = [line for line in self.live if _same_place(line.box, found.box)]
        read = next((line for line in here if not line.unread), None)
        if found.text and read:
            read.readings.append(found)
        elif found.text:
            self.live = [line for line in self.live if not any(line is other for other in here)]
            self.live.append(LiveLine(number, found, self._frame(number)))      # read at last, or new
        elif not here:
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
        self._drop_patterns()
        waiting = [e for e in self.ended if any(self._may_belong(e, line) for line in self.live)]
        complete = [e for e in self.ended if not any(e is other for other in waiting)]
        self.ended = waiting
        unread = [[ended] for ended in complete if ended.line.unread]
        read = [ended for ended in complete if not ended.line.unread]
        subtitles: list[list[Ended]] = []
        for ended in sorted(read, key=lambda e: (e.line.box[1], e.line.start)):
            if any(self._is_part_of(ended, other) for other in read):
                continue
            subtitle = next((s for s in subtitles if self._is_next_line(s[-1], ended)), None)
            if subtitle:
                subtitle.append(ended)
            else:
                subtitles.append([ended])
        return sorted(map(_as_seen, unread + subtitles), key=lambda seen: seen.start)

    def _join_interrupted(self) -> None:
        """The same text again after a gap of a few frames is still the same subtitle. So is another reading of
        the same place at the same time: after a cut a line may be followed anew, because the picture behind
        it has changed."""
        joined: list[Ended] = []
        for ended in sorted(self.ended, key=lambda e: e.line.start):
            before = next((b for b in joined if self._is_same_text(b, ended)), None)
            if before:
                before.join(ended)
            else:
                joined.append(ended)
        self.ended = joined

    def _is_same_text(self, before: Ended, ended: Ended) -> bool:
        if (ended.line.start - before.end > BLINK + 1 or before.line.unread != ended.line.unread
                or not _same_place(before.line.box, ended.line.box)):
            return False
        if before.text == ended.text:
            return True
        shared = min(before.end, ended.end) - ended.line.start
        return shared > min(before.length, ended.length) / 2 and (
            before.text in ended.text or ended.text in before.text
            or similarity(before.text, ended.text) >= ALIKE)

    def _drop_patterns(self) -> None:
        """Unread letters that vanish at once, or stand where a text has been read, are not worth a word."""
        read = [(e.line, e.end) for e in self.ended if not e.line.unread]
        read += [(line, self.waiting) for line in self.live if not line.unread]

        def is_read(unread: Ended) -> bool:
            return any(line.start < unread.end and unread.line.start < end
                       and _same_place(line.box, unread.line.box) for line, end in read)
        self.ended = [e for e in self.ended if not e.line.unread
                      or (e.length >= self.unread_frames and not is_read(e))]

    def _may_belong(self, ended: Ended, line: LiveLine) -> bool:
        """A line still on the screen may be the other line of this subtitle, or the same text again."""
        if ended.line.unread != line.unread:
            return False
        began_together = abs(line.start - ended.line.start) <= self.together
        goes_on = line.start - ended.end <= BLINK + 1 and _same_place(line.box, ended.line.box)
        return began_together or goes_on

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
                confidence=min(confidence for _, confidence in votes), unread=lines[0].unread)


def _with_margin(strip: np.ndarray, box: Box, height: float) -> np.ndarray:
    """The text cut out of the strip; readers want some room around it, but not the next line of text."""
    left, right = max(0, int(box[0] - height / 2)), int(box[2] + height / 2)
    top, bottom = max(0, int(box[1] - height / 4)), int(box[3] + height / 4)
    return strip[top:bottom, left:right].round().astype(np.uint8)
