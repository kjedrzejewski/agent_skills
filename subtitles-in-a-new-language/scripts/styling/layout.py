"""layout.py -- finds a place on the screen for every subtitle.

  arrange(blocks, screen, reserved)    gives each block its place; returns those that found no free one

The rules, in this order:
  1. Dialogue stands at the bottom. When two people talk at once, the second one goes to the top.
  2. A song keeps one place for as long as it lasts.
  3. A text from the picture stands next to its original: below it, above it, beside it, or further away.
  4. Nothing covers another text visible at the same time, and nothing leaves the picture. A text that finds
     no free place is made a little smaller.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Iterator, NamedTuple

BOTTOM = 2                      # places are numbered as on a numeric keypad: 2 at the bottom, 8 at the top
SPOKEN = ("dialogue", "song")   # everything else is text from the picture

EDGE = 20                       # nothing comes closer to the left and right edge of the picture than this
GAP = 11                        # between a text in the picture and its translation
STEP = 12                       # how finely the screen is searched for a free place
NEAR_MIDDLE = 0.07              # an original this close to the middle (part of the width) is taken as centred
RIGHT_SIDE = 0.6                # beyond this part of the width the translation is aligned to the right
SIZES = (1.0, 0.85, 0.7)        # tried one after another

LONG_TEXT = 3                   # lines; such a sign or card goes to the lower black bar if nobody speaks...
BAR_SIZES = (0.8, 1.2)          # ...and if it fits there at a size within these limits
SONG_PAUSE = 20.0               # seconds; after a longer pause a new song begins


# ---------------------------------------------------------------- the screen and what stands on it

@dataclass(frozen=True)
class Box:
    """A rectangle on the screen."""
    left: float
    top: float
    right: float
    bottom: float

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def middle(self) -> float:
        return (self.left + self.right) / 2

    def meets(self, other: Box) -> bool:
        return (min(self.right, other.right) > max(self.left, other.left)
                and min(self.bottom, other.bottom) > max(self.top, other.top))

    def lies_in(self, other: Box) -> bool:
        return (self.left >= other.left and self.right <= other.right
                and self.top >= other.top and self.bottom <= other.bottom)

    def joined_with(self, other: Box) -> Box:
        return Box(min(self.left, other.left), min(self.top, other.top),
                   max(self.right, other.right), max(self.bottom, other.bottom))


@dataclass(frozen=True)
class Screen:
    """The picture, and the places where dialogue belongs."""
    width: float
    height: float
    margin: float                       # between dialogue and the lower or upper edge
    upper_bar: Box | None = None        # black bars: dialogue is written in them
    lower_bar: Box | None = None
    burned_in: Box | None = None        # original subtitles on the film itself: dialogue stays clear of them

    @property
    def usable(self) -> Box:
        return Box(EDGE, 0, self.width - EDGE, self.height)

    @property
    def between_bars(self) -> Box:
        """The film itself."""
        return Box(EDGE, self.upper_bar.bottom if self.upper_bar else 0,
                   self.width - EDGE, self.lower_bar.top if self.lower_bar else self.height)

    @property
    def dialogue_area(self) -> Box:
        """Dialogue that is not in a bar stands at the lower or the upper edge of this area."""
        top, bottom = self.margin, self.height - self.margin
        if self.burned_in and self.burned_in.top < self.height / 2:
            top = self.burned_in.bottom + GAP
        elif self.burned_in:
            bottom = self.burned_in.top - GAP
        return Box(EDGE, top, self.width - EDGE, bottom)

    def bar(self, at_top: bool) -> Box | None:
        return self.upper_bar if at_top else self.lower_bar


@dataclass
class Block:
    """One subtitle that needs a place. Its size includes a little room around the text."""
    number: int
    start: float
    end: float
    kind: str                           # as in cues.json
    lines: int
    width: float
    height: float
    position: int = BOTTOM              # the place wanted
    original: Box | None = None         # the text in the picture that this one translates
    from_device: bool = False
    may_end: float = 0.0                # it may disappear as early as this, if another text needs the place
    place: Box | None = None            # the result: where it stands...
    anchor: int = BOTTOM                # ...to which point of that place the text is fixed...
    size: float = 1.0                   # ...and how much smaller or larger it had to become


@dataclass(frozen=True)
class Reserved:
    """A part of the screen that stays free for a while, because the film itself shows a subtitle there."""
    start: float
    end: float
    place: Box


class Option(NamedTuple):
    """A possible place, and the point of it to which the text is fixed."""
    place: Box
    anchor: int


def spot(position: int, width: float, height: float, area: Box) -> Box:
    """A box of this size at a place of the numeric keypad inside an area: 2 bottom centre, 9 top right."""
    column, row = (position - 1) % 3, (position - 1) // 3
    left = area.left + column / 2 * (area.width - width)
    top = area.bottom - height - row / 2 * (area.height - height)
    return Box(left, top, left + width, top + height)


# ---------------------------------------------------------------- where a text may go, the best place first

def side_of_screen(block: Block, size: float, at_top: bool, screen: Screen) -> Option:
    """The usual place at the bottom or at the top. With black bars, dialogue and songs stand in them, while
    a text from the picture whose original is not known stays on the film."""
    width, height, column = block.width * size, block.height * size, (block.position - 1) % 3 + 1
    position = column + 6 if at_top else column
    bar = screen.bar(at_top)
    if bar and block.kind in SPOKEN and height <= bar.height:
        inside = Box(EDGE, bar.top, screen.width - EDGE, bar.bottom)
        return Option(spot(column + 3, width, height, inside), column + 3)
    area = screen.dialogue_area
    if bar:
        area = screen.usable if block.kind in SPOKEN else screen.between_bars
    return Option(spot(position, width, height, area), position)


def options_at_sides(block: Block, size: float, screen: Screen) -> Iterator[Option]:
    """The wanted side of the screen, the other side, then rows between them."""
    at_top = block.position > 6
    first, anchor = side_of_screen(block, size, at_top, screen)
    yield Option(first, anchor)
    yield side_of_screen(block, size, not at_top, screen)
    for distance in range(STEP, int(screen.height), STEP):
        top = first.top + (distance if at_top else -distance)
        yield Option(Box(first.left, top, first.right, top + first.height), anchor)


def options_near(original: Box, block: Block, size: float, screen: Screen) -> Iterator[Option]:
    """Below the original, above it, beside it, further and further away; at last on the original itself."""
    width, height = block.width * size, block.height * size
    if abs(original.middle - screen.width / 2) < NEAR_MIDDLE * screen.width:
        left, anchor = original.middle - width / 2, 8
    elif original.middle > RIGHT_SIDE * screen.width:
        left, anchor = original.right - width, 9
    else:
        left, anchor = original.left, 7
    left = min(max(left, EDGE), screen.width - EDGE - width)

    def at(top: float) -> Option:
        return Option(Box(left, top, left + width, top + height), anchor)

    below, above = original.bottom + GAP, original.top - GAP - height
    beside = (original.top + original.bottom - height) / 2
    yield at(below)
    yield at(above)
    yield Option(Box(original.right + GAP, beside, original.right + GAP + width, beside + height), 7)
    yield Option(Box(original.left - GAP - width, beside, original.left - GAP, beside + height), 9)
    for distance in range(STEP, int(screen.height), STEP):
        yield at(below + distance)
        yield at(above - distance)
    for top in range(int(screen.height - height), 0, -STEP):
        yield at(top)


def options(block: Block, size: float, screen: Screen) -> Iterator[Option]:
    if block.original and block.kind != "dialogue":
        return options_near(block.original, block, size, screen)
    return options_at_sides(block, size, screen)


# ---------------------------------------------------------------- choosing a free place

def share_time(a: Block | Reserved, b: Block | Reserved) -> bool:
    return min(a.end, b.end) - max(a.start, b.start) > 0.001


def can_follow(a: Block | Reserved, b: Block | Reserved) -> bool:
    """Whether the earlier of the two may simply end when the later one begins."""
    first, second = sorted((a, b), key=lambda item: item.start)
    return isinstance(first, Block) and second.start >= first.may_end


class Arrangement:
    """The blocks that have their place already, and the parts of the screen that stay free."""

    def __init__(self, blocks: list[Block], screen: Screen, reserved: list[Reserved]):
        self.blocks, self.screen = blocks, screen
        self.taken: list[Block | Reserved] = list(reserved)

    def rivals(self, block: Block, place: Box) -> list[Block | Reserved]:
        """What stands there at the same time."""
        return [other for other in self.taken if share_time(other, block) and other.place.meets(place)]

    def is_free(self, block: Block, place: Box) -> bool:
        return (place.lies_in(self.screen.usable)
                and all(can_follow(block, rival) for rival in self.rivals(block, place)))

    def hides_other_original(self, block: Block, place: Box) -> bool:
        """Whether the place covers a sign or caption whose translation belongs to another block."""
        return any(other is not block and other.original and share_time(other, block)
                   and other.original.meets(place) for other in self.blocks)

    def settle(self, block: Block, option: Option, size: float = 1.0) -> None:
        """Give the block its place. If the text before or after it needs the same one, the earlier of the
        two ends sooner."""
        block.place, block.anchor, block.size = option.place, option.anchor, size
        for rival in self.rivals(block, block.place):
            if can_follow(block, rival):
                first, second = sorted((block, rival), key=lambda item: item.start)
                first.end = min(first.end, second.start)
        self.taken.append(block)

    def place(self, block: Block) -> bool:
        """The first free place; False if there is none, so that the block covers something."""
        for size in SIZES:
            for spare_originals in (True, False):
                for option in options(block, size, self.screen):
                    if self.is_free(block, option.place) and not (
                            spare_originals and self.hides_other_original(block, option.place)):
                        self.settle(block, option, size)
                        return True
        self.settle(block, next(options(block, 1.0, self.screen)))
        return False

    def place_in_bar(self, block: Block) -> bool:
        """A long sign or card goes to the lower black bar if it is free: there it hides nothing."""
        bar = self.screen.lower_bar
        if not bar or block.kind not in ("sign", "card") or block.lines < LONG_TEXT:
            return False
        size = min(BAR_SIZES[1], bar.height / block.height, self.screen.usable.width / block.width)
        place = spot(5, block.width * size, block.height * size, bar)
        if size < BAR_SIZES[0] or self.rivals(block, place):
            return False
        self.settle(block, Option(place, 5), size)
        return True

    def place_song(self, song: list[Block]) -> list[Block]:
        """One place for all lines of a song, so that they do not jump about. If there is none, or if lines
        overlap in time, each line gets its own. Returns the lines that found no free place."""
        in_turn = all(not share_time(a, b) or can_follow(a, b) for a, b in combinations(song, 2))
        for same_place in zip(*(options(line, 1.0, self.screen) for line in song)) if in_turn else ():
            if all(self.is_free(line, option.place) for line, option in zip(song, same_place)):
                for line, option in zip(song, same_place):
                    self.settle(line, option)
                return []
        return [line for line in song if not self.place(line)]


def songs(lines: list[Block]) -> Iterator[list[Block]]:
    """Lines of songs, grouped into whole songs."""
    song: list[Block] = []
    for line in lines:
        if song and line.start - song[-1].end > SONG_PAUSE:
            yield song
            song = []
        song.append(line)
    if song:
        yield song


def arrange(blocks: list[Block], screen: Screen, reserved: list[Reserved]) -> list[Block]:
    """Give every block its place. Returns the blocks for which no place was free."""
    in_time = sorted(blocks, key=lambda block: (block.start, block.number))
    dialogue = [block for block in in_time if block.kind == "dialogue"]
    voices = sorted(dialogue, key=lambda block: block.from_device)      # a radio makes way for people
    arrangement = Arrangement(blocks, screen, reserved)
    crowded = [block for block in voices if not arrangement.place(block)]
    for song in songs([block for block in in_time if block.kind == "song"]):
        crowded += arrangement.place_song(song)
    for block in in_time:
        if block.kind not in SPOKEN and not arrangement.place_in_bar(block) and not arrangement.place(block):
            crowded.append(block)
    return crowded
