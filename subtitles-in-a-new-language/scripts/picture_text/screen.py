"""screen.py -- from readings of single frames to a list of texts: signs, captions, cards, documents, screens.

The same text at about the same place in consecutive frames is one text. A text that is there nearly all
the time is a watermark, and at the end of the film full or scrolling pictures are credits; each of these
becomes a single row."""
from __future__ import annotations

from dataclasses import dataclass, field

from common.languages import main_script

from .lines import Box, Line, around, normal, similarity, vote

# Is it the same text as in the frame before?
SIMILAR = 0.5               # from here on it is; small letters are read differently from frame to frame
LOST_FOR = 2                # frames in which a text may be overlooked before it counts as gone
SCROLL_STEP = 30.0          # % of the height that a line of credits may move up from one reading to the next
SCROLL_SIMILAR = 0.75       # but a line that has moved so far must be read nearly the same

# Is it a watermark?
PERMANENT = 0.4             # visible for this part of the time …
PERMANENT_SECONDS = 15.0    # … and at least this long

# Is it a part of the credits?
CREDITS_AFTER = 0.6         # they are looked for in the last part of the film only: a text that scrolls at
#                             the beginning usually tells the story
CREDIT_LINES = 6            # a picture with so many lines may be a page of credits
SCROLLED = 15.0             # % of the height; a line that has moved up at least this far scrolls
CREDIT_SECONDS = 45.0       # still pages of credits last at least this long,
SCROLL_SECONDS = 10.0       # scrolling ones at least this long
CREDIT_GAP = 6.0            # s without such pictures do not end the credits


@dataclass
class ScreenText:
    """A text in the picture from its first to its last frame; boxes in % of the picture."""
    first: float                                    # time of the first and of the last frame that showed it
    last: float
    boxes: list[Box]
    readings: list[Line] = field(repr=False)
    note: str = ""
    exact: bool = False                             # `first` and `last` are exact limits, not just readings

    @property
    def text(self) -> str:
        return vote(self.readings)[0]

    @property
    def travel(self) -> float:
        """How far it has moved up, in % of the height of the picture."""
        return self.boxes[0][1] - self.boxes[-1][1]


# ---------------------------------------------------------------- following texts from frame to frame

def follow_texts(frames: list[tuple[float, list[Line]]]) -> list[ScreenText]:
    """Texts in the order of appearance; a slow movement of the camera does not split them."""
    live: list[ScreenText] = []
    ended: list[ScreenText] = []
    for index, (time, lines) in enumerate(frames):
        oldest = frames[max(0, index - LOST_FOR - 1)][0]
        ended += [text for text in live if text.last < oldest]
        live = [text for text in live if text.last >= oldest]
        for line in lines:
            same = _same_text(line, [text for text in live if text.last < time])
            if same:
                same.last = time
                same.boxes.append(line.box)
                same.readings.append(line)
            else:
                live.append(ScreenText(time, time, [line.box], [line]))
    return sorted(ended + live, key=lambda text: (text.first, text.boxes[0][1]))


def _same_text(line: Line, texts: list[ScreenText]) -> ScreenText | None:
    """The text of earlier frames that this line continues."""
    best, best_similarity = None, 0.0
    for text in texts:
        alike = similarity(text.readings[-1].text, line.text)
        near = alike >= SIMILAR and _near(text.boxes[-1], line.box)
        scrolled = alike >= SCROLL_SIMILAR and _scrolled(text.boxes[-1], line.box)
        if (near or scrolled) and alike > best_similarity:
            best, best_similarity = text, alike
    return best


def _near(a: Box, b: Box) -> bool:
    """Close enough for the same text after the camera has moved a little."""
    width, height = max(a[2] - a[0], b[2] - b[0]), max(a[3] - a[1], b[3] - b[1])
    aside, down = abs(a[0] + a[2] - b[0] - b[2]) / 2, abs(a[1] + a[3] - b[1] - b[3]) / 2
    return aside <= 0.45 * width and down <= 3 * height


def _scrolled(before: Box, now: Box) -> bool:
    """Straight up in the same column."""
    same_column = abs(before[0] - now[0]) < 1.5 and abs(before[2] - now[2]) < 1.5
    return same_column and 0 < before[1] - now[1] < SCROLL_STEP


def is_noise(text: ScreenText, is_sure) -> bool:
    """Short or unsure readings seen only once are mostly patterns in the film that look like letters."""
    one_is_enough = main_script(text.text) in ("Hani", "Kana", "Hang")          # a character can be a word
    letters = len(normal(text.text)) * (3 if one_is_enough else 1)
    sure = any(is_sure(line.confidence) for line in text.readings)
    if letters < 3:
        return not (sure and len(text.readings) >= 3)
    if len(text.readings) > 1:
        return False
    return not sure or (letters < 6 and text.readings[0].confidence < 0.9)


# ---------------------------------------------------------------- watermarks and credits

def fold_watermarks(texts: list[ScreenText], seconds: float, step: float) -> list[ScreenText]:
    """A text that is at the same place for a large part of the time becomes one row, before all others."""
    groups: list[list[ScreenText]] = []
    for text in texts:
        group = next((g for g in groups if _same_spot(g[0], text)
                      and similarity(g[0].text, text.text) >= 0.7), None)
        if group:
            group.append(text)
        else:
            groups.append([text])
    enough = max(PERMANENT * seconds, min(PERMANENT_SECONDS, 0.8 * seconds))
    result = []
    for group in groups:
        if sum(text.last - text.first + step for text in group) < enough:
            result += group
            continue
        readings = [line for text in group for line in text.readings]
        result.append(ScreenText(group[0].first, max(text.last for text in group), [around(group[0].boxes)],
                                 readings, "always there: a watermark"))
    return sorted(result, key=lambda text: (not text.note, text.first))


def _same_spot(a: ScreenText, b: ScreenText) -> bool:
    return all(abs(x - y) < 3 for x, y in zip(a.boxes[0], b.boxes[0]))


def fold_credits(texts: list[ScreenText], frames: list[tuple[float, list[Line]]]) -> list[ScreenText]:
    """Everything during the credits becomes one row."""
    stretch = _credits(texts, frames)
    if not stretch:
        return texts
    start, end = stretch
    folded = [text for text in texts if not text.note and start <= (text.first + text.last) / 2 <= end]
    kept = [text for text in texts if not any(text is other for other in folded)]
    summary = f"({len(folded)} lines: {folded[0].text} … {folded[-1].text})"
    row = ScreenText(start, end, [around([box for text in folded for box in text.boxes])],
                     [Line(summary, 1.0, folded[0].boxes[0])], "credits")
    before = [text for text in kept if text.note or text.first < start]
    after = [text for text in kept if not text.note and text.first >= start]
    return [*before, row, *after]


def _credits(texts: list[ScreenText], frames: list[tuple[float, list[Line]]]) -> tuple[float, float] | None:
    """(first, last frame) of the longest stretch near the end of the film with full or scrolling pictures."""
    scrolling = [text for text in texts if text.travel >= SCROLLED]
    begin = frames[0][0] + CREDITS_AFTER * (frames[-1][0] - frames[0][0])
    stretches: list[dict] = []
    for time, lines in frames:
        moving = sum(text.first <= time <= text.last for text in scrolling) >= 2
        if time < begin or not (moving or len(lines) >= CREDIT_LINES):
            continue
        if not stretches or time - stretches[-1]["end"] > CREDIT_GAP:
            stretches.append({"start": time, "end": time, "scrolls": False})
        stretches[-1]["end"] = time
        stretches[-1]["scrolls"] |= moving
    long_enough = [s for s in stretches
                   if s["end"] - s["start"] >= (SCROLL_SECONDS if s["scrolls"] else CREDIT_SECONDS)]
    longest = max(long_enough, key=lambda s: s["end"] - s["start"], default=None)
    return (longest["start"], longest["end"]) if longest else None


# ---------------------------------------------------------------- cards

def join_cards(texts: list[ScreenText], step: float) -> list[list[ScreenText]]:
    """Lines that stand one under another at the same time are one card, sign or document."""
    cards: list[list[ScreenText]] = []
    for text in texts:
        card = next((card for card in reversed(cards) if _is_next_line(card[-1], text, step)), None)
        if card:
            card.append(text)
        else:
            cards.append([text])
    return cards


def _is_next_line(upper: ScreenText, lower: ScreenText, step: float) -> bool:
    if upper.note or lower.note:
        return False
    if abs(upper.first - lower.first) > step or abs(upper.last - lower.last) > step:
        return False
    (left, top, right, bottom), (left2, top2, right2, bottom2) = upper.boxes[0], lower.boxes[0]
    height, height2 = bottom - top, bottom2 - top2
    directly_below = 0 < top2 - top < 2.6 * max(height, height2)
    same_size = 0.6 < height2 / max(height, 0.01) < 1.7
    overlap = min(right, right2) - max(left, left2)
    return directly_below and same_size and overlap > 0.4 * min(right - left, right2 - left2)
