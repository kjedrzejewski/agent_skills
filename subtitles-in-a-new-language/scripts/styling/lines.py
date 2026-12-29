"""lines.py -- writes the lines of a subtitle the way an ASS file needs them, and measures their width.

  typesetter = Typesetter(lang, original, …)       chooses a font for the language
  typesetter.font_size(look)                       font size that gives letters as large as the look asks for
  typesetter.width(line, look)                     width of a line on the screen
  typesetter.write(line, look)                     the line with tags for fonts, slant, direction of writing

A font rarely has every character. Where it lacks some (a Japanese word in a German line), the line changes to
a font that has them and back again, because many players would draw empty boxes.
"""
from __future__ import annotations

import re
import unicodedata

from common.languages import MEMBERS, TABLE, Language, script_of, text_length, wrap
from common.subtitles import ASS_TAG, HTML_TAG

from .fonts import first_installed, installed
from .settings import Look

ARIAL_LETTERS = 0.895                   # size of Arial's letters as a part of its font size (see fonts.py)
USUAL_LETTERS = 0.86                    # the same for a font that is not installed here: a common value
RIGHT_TO_LEFT_MARK = "\u200f"           # invisible; tells the player that the line runs from right to left
WORD_JOINER = "\u2060"                  # invisible; separates a backslash from the letter after it
EMPHASIS = re.compile(r"</?[biu]>|\{\\[biu][01]\}", re.I)


# ---------------------------------------------------------------- text and its markup

def without_tags(text: str) -> str:
    return HTML_TAG.sub("", ASS_TAG.sub("", text))


def as_ass_tag(tag: str) -> str:
    """"<i>" becomes "{\\i1}", "</i>" becomes "{\\i0}"."""
    return tag if tag.startswith("{") else f"{{\\{tag[-2].lower()}{0 if tag.startswith('</') else 1}}}"


def pieces(line: str) -> list[tuple[str, bool]]:
    """The line cut into words and tags for bold, italics and underline: (piece, whether it is a tag). Other
    markup is left out, because the look comes from the style file."""
    result, end = [], 0
    for match in EMPHASIS.finditer(line):
        result += [(without_tags(line[end:match.start()]), False), (as_ass_tag(match[0]), True)]
        end = match.end()
    result.append((without_tags(line[end:]), False))
    return [(piece, is_tag) for piece, is_tag in result if piece]


def words_of(line: str) -> str:
    """The line without any markup."""
    return "".join(piece for piece, is_tag in pieces(line) if not is_tag)


def escaped(text: str) -> str:
    """Braces and backslashes have a meaning of their own in ASS files."""
    return text.replace("\\", "\\" + WORD_JOINER).replace("{", r"\{").replace("}", r"\}")


# ---------------------------------------------------------------- fonts and measures

class Typesetter:
    """Writes and measures lines in one language."""

    def __init__(self, lang: Language, original: Language, font: str | None, scale: float,
                 sample: str):
        """`original`: language of the film, whose words may appear in the translation. `font`: the user's
        choice. `scale`: how much larger the letters of this script are. `sample`: the texts to be written."""
        self.lang, self.original, self.scale = lang, original, scale
        self.own_scripts = MEMBERS.get(lang.script, {lang.script})
        families = [font] if font else lang.fonts
        present = [found for found in map(installed, families) if found]
        letters = "".join(dict.fromkeys(c for c in sample if script_of(c) in self.own_scripts))
        self.font = min(present, key=lambda candidate: len(candidate.missing(letters)), default=None)
        self.family = self.font.family if self.font else families[0]
        self.other_fonts: dict[str, str] = {}       # other fonts in use -> the characters they are needed for
        self.without_font: set[str] = set()         # characters no installed font has

    def font_size(self, look: Look, factor: float = 1.0, family: str = "") -> int:
        """Font size for the ASS file. There it is the height of a line, which every font fills in its own
        way: at the same number the letters of one font may be a third smaller than those of another."""
        font = installed(family or self.family, look.bold)
        letters = font.letter_size if font else USUAL_LETTERS
        return round(look.size * factor * self.scale * ARIAL_LETTERS / letters)

    def _family_for(self, character: str) -> str:
        """The main font, or another one if the main one does not have the character."""
        if self.font is None or not self.font.missing(character):
            return self.family
        for family, characters in self.other_fonts.items():
            if character in characters:
                return family
        families = [*self.original.fonts,
                    *(name for script in TABLE["scripts"].values() for name in script["fonts"])]
        other = first_installed(families, character)
        if other is None:
            self.without_font.add(character)
            return self.family
        self.other_fonts[other.family] = self.other_fonts.get(other.family, "") + character
        return other.family

    def _runs(self, text: str) -> list[tuple[str, str]]:
        """The text cut where the font changes: (font, characters). Marks stay with their letter."""
        runs: list[tuple[str, str]] = []
        for character in text:
            is_mark = runs and unicodedata.category(character) in ("Mn", "Mc", "Me", "Cf")
            family = runs[-1][0] if is_mark else self._family_for(character)
            if runs and runs[-1][0] == family:
                runs[-1] = family, runs[-1][1] + character
            else:
                runs.append((family, character))
        return runs

    def width(self, line: str, look: Look, factor: float = 1.0) -> float:
        total = 0.0
        for family, text in self._runs(words_of(line)):
            size, font = self.font_size(look, factor, family), installed(family, look.bold)
            if font:
                total += font.width(text, size)
            else:
                wide = sum(unicodedata.east_asian_width(character) in "WF" for character in text)
                narrow = (len(text) - wide) * min(0.5, self.lang.character_width)
                total += size * (wide * USUAL_LETTERS + narrow)
        return total

    def write(self, line: str, look: Look, factor: float = 1.0) -> str:
        """The line as it goes into the ASS file."""
        result = RIGHT_TO_LEFT_MARK if self._starts_the_wrong_way(line) else ""
        back = f"{{\\fn{self.family}\\fs{self.font_size(look, factor)}}}"
        for piece, is_tag in pieces(line):
            if is_tag:
                result += piece
                continue
            for family, text in self._runs(piece):
                if family == self.family:
                    result += escaped(text)
                else:
                    size = self.font_size(look, factor, family)
                    result += f"{{\\fn{family}\\fs{size}}}{escaped(text)}{back}"
        return result

    def _starts_the_wrong_way(self, line: str) -> bool:
        """A line of Arabic or Hebrew that begins with a Latin word would be laid out from left to right."""
        first = next((script_of(character) for character in words_of(line) if script_of(character)), "")
        return self.lang.right_to_left and first not in self.own_scripts

    def fit(self, text: str, look: Look, room: float) -> list[str]:
        """The lines of a text. One that is wider than the room is broken again."""
        result = []
        for line in text.split("\n"):
            excess = self.width(line, look) / room
            if excess > 1:
                line = wrap(line, self.lang, max(1, int(text_length(line, self.lang) / excess)))
            result += line.split("\n")
        return [line.strip() for line in result if line.strip()]
