"""fonts.py -- the installed fonts: which of them can draw a text, and how wide the text will be.

  installed("Arial")              Font, or None when there is no such font
  first_installed(names, text)    the first of these fonts that is installed and has all these characters
  font.width("Hello", 47)         width of a line at this font size of an ASS file
  font.missing("Hello 光")         characters the font lacks; many players show them as empty boxes

The font files are read directly, so no other program is needed and every system gives the same answer.
Fonts that have no file of their own do not count: some systems keep a few to themselves, and players cannot
open them.
"""
from __future__ import annotations

import functools
import os
import struct
import unicodedata
from pathlib import Path
from typing import BinaryIO, Iterator

from common.system import SYSTEM

FONT_FILES = (".ttf", ".otf", ".ttc", ".otc")
NORMAL, BOLD = 400, 700             # weight of the letters, as font files count it
NEEDED_TABLES = {"name", "head", "hhea", "hmtx", "cmap"}        # parts of a font file that are read here
FAMILY_NAMES = (1, 16)              # numbers of the family name in the table "name"
UNICODE_TABLES = {(0, 3), (0, 4), (0, 6), (3, 1), (3, 10)}      # (platform, encoding) of tables with Unicode


def font_folders() -> list[Path]:
    """The standard places of fonts in this system: those of the system, of all users, and one's own."""
    home, environment = Path.home(), os.environ
    if SYSTEM == "Darwin":
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), home / "Library/Fonts"]
    if SYSTEM == "Windows":
        return [Path(environment.get("WINDIR", r"C:\Windows")) / "Fonts",
                Path(environment.get("LOCALAPPDATA", home / "AppData/Local")) / "Microsoft/Windows/Fonts"]
    shared = environment.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    own = environment.get("XDG_DATA_HOME") or home / ".local/share"
    return [Path(folder) / "fonts" for folder in (own, *shared.split(":"))] + [home / ".fonts"]


# ---------------------------------------------------------------- font files

def unpack(layout: str, data: bytes, position: int = 0) -> tuple:
    """Numbers from binary data. Font files store the highest byte first."""
    return struct.unpack_from(">" + layout, data, position)


def fonts_in_file(file: BinaryIO) -> list[int]:
    """Where each font begins; a collection (.ttc) holds several."""
    head = file.read(12)
    if head[:4] != b"ttcf":
        return [0]
    count = unpack("L", head, 8)[0]
    return list(unpack(f"{count}L", file.read(4 * count)))


def table_places(file: BinaryIO, font_start: int) -> dict[str, tuple[int, int]]:
    """{name: (start, length)} of the tables a font consists of."""
    file.seek(font_start)
    count = unpack("H", file.read(12), 4)[0]
    rows = (unpack("4sLLL", file.read(16)) for _ in range(count))
    return {name.decode("latin-1"): (start, length) for name, _, start, length in rows}


def read_table(file: BinaryIO, places: dict[str, tuple[int, int]], name: str) -> bytes:
    """Contents of one table; empty when the font does not have it."""
    start, length = places.get(name, (0, 0))
    file.seek(start)
    return file.read(length)


def family_names(table: bytes) -> set[str]:
    """Names of the family in all languages, from the table "name"."""
    _, count, texts = unpack("HHH", table)
    names = set()
    for i in range(count):
        platform, _, _, number, length, start = unpack("6H", table, 6 + 12 * i)
        if number in FAMILY_NAMES:
            raw = table[texts + start:texts + start + length]
            names.add(raw.decode("latin-1" if platform == 1 else "utf-16-be", "replace"))
    return names


def glyph_numbers(table: bytes) -> dict[int, int]:
    """Code of a character -> number of its picture (glyph), from the table "cmap"."""
    glyphs: dict[int, int] = {}
    for i in range(unpack("H", table, 2)[0]):
        platform, encoding, start = unpack("HHL", table, 4 + 8 * i)
        kind = unpack("H", table, start)[0]
        if (platform, encoding) not in UNICODE_TABLES:
            continue
        if kind == 4:                       # ranges of codes up to FFFF
            size = unpack("H", table, start + 6)[0]
            columns = [start + 14, start + 16 + size, start + 16 + 2 * size, start + 16 + 3 * size]
            for k in range(0, size, 2):
                last, first, shift, distance = (unpack("H", table, column + k)[0] for column in columns)
                for code in range(first, min(last, 0xFFFE) + 1):
                    glyph = code
                    if distance:
                        glyph = unpack("H", table, columns[3] + k + distance + 2 * (code - first))[0]
                    if glyph:
                        glyphs[code] = (glyph + shift) % 0x10000
        elif kind == 12:                    # ranges of any codes
            for k in range(unpack("L", table, start + 12)[0]):
                first, last, glyph = unpack("LLL", table, start + 16 + 12 * k)
                glyphs.update(zip(range(first, last + 1), range(glyph, glyph + last - first + 1)))
    return {code: glyph for code, glyph in glyphs.items() if glyph}


# ---------------------------------------------------------------- joined letters

def joined_forms() -> dict[tuple[str, str], str]:
    """(Arabic letter, "<initial>") -> the character for this form of it; Unicode has a table of them."""
    forms = {}
    for code in range(0xFB50, 0xFEFD):
        kind, *letters = unicodedata.decomposition(chr(code)).split() or [""]
        if len(letters) == 1:
            forms[chr(int(letters[0], 16)), kind] = chr(code)
    return forms


JOINED_FORMS = joined_forms()


def as_joined(text: str) -> str:
    """Arabic letters in the form they take inside a word, often much narrower than the single letter."""
    letters = [c for c in text if unicodedata.category(c) != "Mn"]
    result = ""
    for before, letter, after in zip([" ", *letters], letters, [*letters[1:], " "]):
        to_previous = (before, "<initial>") in JOINED_FORMS and (letter, "<final>") in JOINED_FORMS
        to_next = (letter, "<initial>") in JOINED_FORMS and (after, "<final>") in JOINED_FORMS
        kind = {(True, True): "<medial>", (True, False): "<final>",
                (False, True): "<initial>", (False, False): "<isolated>"}[to_previous, to_next]
        result += JOINED_FORMS.get((letter, kind), letter)
    return result


# ---------------------------------------------------------------- one font

class Font:
    """An installed font. The widths of its characters are read from the file when first needed."""

    def __init__(self, family: str, path: Path, places: dict[str, tuple[int, int]], weight: int,
                 slanted: bool):
        self.family, self.path, self.places = family, path, places
        self.weight, self.slanted = weight, slanted

    @functools.cached_property
    def _measures(self) -> tuple[dict[int, float], float]:
        """(width of every character, size of the letters), as a part of the font size in an ASS file."""
        with open(self.path, "rb") as file:
            head, line, metrics, widths, characters = (
                read_table(file, self.places, name) for name in ("head", "hhea", "OS/2", "hmtx", "cmap"))
        above, below = unpack("HH", metrics, 74) if len(metrics) >= 78 else (0, 0)
        if not above + below:
            above, below = unpack("hh", line, 4)
            below = -below
        height = above + below              # the font size in an ASS file is the height of this whole line
        count = unpack("H", line, 34)[0]    # the last width in the table is valid for all later glyphs
        advances = [unpack("H", widths, 4 * i)[0] for i in range(count)]
        return ({code: advances[min(glyph, count - 1)] / height
                 for code, glyph in glyph_numbers(characters).items()}, unpack("H", head, 18)[0] / height)

    @property
    def letter_size(self) -> float:
        """Size of the letters (em) at font size 1. It differs a lot: 0.90 in Arial, 0.67 in some others."""
        return self._measures[1]

    def missing(self, text: str) -> str:
        """Characters of the text this font does not have, each once."""
        widths = self._measures[0]
        return "".join(character for character in dict.fromkeys(text) if ord(character) not in widths
                       and unicodedata.category(character) not in ("Cf", "Cc", "Zs"))

    def width(self, text: str, size: float) -> float:
        """Width of one line. Marks above and below letters take no room."""
        widths = self._measures[0]
        return size * sum(widths.get(ord(character), self.letter_size) for character in as_joined(text)
                          if unicodedata.category(character) not in ("Mn", "Me", "Cf"))


# ---------------------------------------------------------------- all fonts

def fonts_of(path: Path) -> Iterator[Font]:
    """Every font in a file, once under each of its family names."""
    with open(path, "rb") as file:
        for start in fonts_in_file(file):
            places = table_places(file, start)
            if not NEEDED_TABLES <= places.keys():
                continue
            metrics = read_table(file, places, "OS/2")
            weight = unpack("H", metrics, 4)[0] if metrics else NORMAL
            slanted = bool(unpack("H", metrics, 62)[0] & 1) if metrics else False
            for family in family_names(read_table(file, places, "name")):
                yield Font(family, path, places, weight, slanted)


@functools.lru_cache(maxsize=None)
def all_fonts() -> dict[str, list[Font]]:
    """Lowercase family name -> its fonts (normal, bold, slanted…). Takes a fraction of a second."""
    found: dict[str, list[Font]] = {}
    for folder in font_folders():
        for path in sorted(folder.rglob("*")) if folder.is_dir() else []:
            if path.suffix.lower() in FONT_FILES and not path.name.startswith("._"):
                try:
                    for font in fonts_of(path):
                        found.setdefault(font.family.lower(), []).append(font)
                except (OSError, struct.error):
                    continue                # a damaged or unusual file: as good as not there
    return found


@functools.lru_cache(maxsize=None)
def installed(family: str, bold: bool = False) -> Font | None:
    """The upright font of a family with the wanted weight, or the nearest one it has."""
    wanted = BOLD if bold else NORMAL
    candidates = all_fonts().get(family.lower(), [])
    return min(candidates, key=lambda font: (font.slanted, abs(font.weight - wanted)), default=None)


def first_installed(families: list[str], text: str = "") -> Font | None:
    """The first of these fonts that is installed and contains every character of the text."""
    fonts = (installed(family) for family in families)
    return next((font for font in fonts if font and not font.missing(text)), None)
