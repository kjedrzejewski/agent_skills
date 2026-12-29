"""picture.py -- the size of the layout, the black bars, and where the film itself shows a text.

An ASS file has units of its own, and the player stretches them over the picture. The layout is as large as
the picture on a 1920 × 1080 screen, so sizes look the same in every film and letters are never distorted.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from common.languages import script_of
from common.media import parse_region, picture_shape
from common.system import fail

from .layout import SPOKEN, Box, Screen, spot
from .settings import Settings

FULL_HD = (1920, 1080)
LOWER_PART = 0.66                           # subtitles burned into the film lie below this part of its height
STRAYS = 0.05                               # this part of them may reach higher than the others
WIDE_LETTER, NARROW_LETTER = 0.0265, 0.0145     # usual burned-in letters, as a part of the picture width
SPARE = 0.12                                # added on both sides of a text that gets covered (part of it)
NARROWEST = 600                             # a field that covers a burned-in text is at least this wide


# ---------------------------------------------------------------- the picture

@dataclass(frozen=True)
class Film:
    """Size of the picture in pixels, and its shape (width : height) on the screen."""
    width: int = 1920
    height: int = 1080
    shape: float = 1920 / 1080


def look_at(video: Path) -> Film:
    """The picture as a player shows it."""
    shape = picture_shape(video)
    return Film(shape.width, shape.height, shape.width * shape.pixel / shape.height)


def layout_size(film: Film) -> tuple[int, int]:
    """The picture as it fills a 1920 × 1080 screen; one that is taller than wide is 1080 wide."""
    width, height = FULL_HD
    if film.shape < 1:
        return height, round(height / film.shape)
    if film.shape < width / height:
        return round(height * film.shape), height
    return width, round(width / film.shape)


def region_box(text: str, film: Film | None, size: tuple[int, int]) -> Box:
    """"x:y:width:height" in pixels of the film or in percent -> a box in the layout."""
    if film is None and not re.fullmatch(r"[\d.]+%(:[\d.]+%){3}", text):
        fail(f"The region {text} is given in pixels, so the size of the picture is needed: add --video "
             "movie.mkv, or give the region in percent.")
    film = film or Film()
    x, y, width, height = parse_region(text, film.width, film.height)
    across, down = size[0] / film.width, size[1] / film.height
    return Box(x * across, y * down, (x + width) * across, (y + height) * down)


def make_screen(settings: Settings, film: Film | None, cues: list[dict]) -> Screen:
    """The picture with its black bars and burned-in subtitles. If the style file says nothing about them, the
    cues may know where the film shows its subtitles."""
    size = layout_size(film or Film())
    bars = {side: region_box(region, film, size) for side, region in (settings.bars or {}).items() if region}
    burned_in = region_box(settings.burned_in, film, size) if settings.burned_in else None
    if not bars and not burned_in:
        known = [box_of(cue, size) for cue in cues if cue["kind"] == "dialogue" and cue.get("box")]
        low = sorted((box for box in known if box.top > LOWER_PART * size[1]), key=lambda box: box.top)
        if low:
            burned_in = Box(min(box.left for box in low), low[int(len(low) * STRAYS)].top,
                            max(box.right for box in low), max(box.bottom for box in low))
    return Screen(*size, settings.margin, bars.get("top"), bars.get("bottom"), burned_in)


# ---------------------------------------------------------------- texts in the picture

def box_of(cue: dict, size: tuple[float, float]) -> Box | None:
    """Place of the original, if cues.json knows it (field "box": left, top, right, bottom in percent)."""
    if not cue.get("box"):
        return None
    left, top, right, bottom = cue["box"]
    return Box(left * size[0] / 100, top * size[1] / 100, right * size[0] / 100, bottom * size[1] / 100)


def original_place(cue: dict, position: int, screen: Screen) -> Box | None:
    """Where the film shows the original of this cue. If the place of a subtitle in a black bar is not known,
    its width is estimated from the text."""
    known = box_of(cue, (screen.width, screen.height))
    if known or cue["kind"] not in SPOKEN:
        return known
    bar = screen.bar(position > 6)
    if not bar:
        return screen.burned_in if cue["kind"] == "dialogue" and position < 7 else None
    widths = [sum(WIDE_LETTER if script_of(letter) in ("Hani", "Kana", "Hang") else NARROW_LETTER
                  for letter in line) for line in cue.get("text", "").split("\n")]
    width = min(max(widths) * screen.width, bar.width)
    return spot((position - 1) % 3 + 4, width, bar.height, bar)


def field_over(original: Box, bar: Box) -> Box:
    """The part of a black bar that has to be painted over to hide a text in it. It may be generous, because
    black on black is not seen."""
    half = max(original.width * (0.5 + SPARE) + 20, NARROWEST / 2)
    return Box(max(bar.left, original.middle - half), bar.top,
               min(bar.right, original.middle + half), bar.bottom)
