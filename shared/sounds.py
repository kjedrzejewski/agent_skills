"""sounds.py -- how a text sounds, for comparing it with what was heard.

  sounds_of(lang)               -> a function: text -> {place of a character: its sound}, or None if nobody knows
  letters(text, sounds)         the text as it sounds, without spaces, punctuation, accents and capitals
  in_other_script(text, lang)   whether Chinese is written in the other one of its two scripts

Speech recognition does not know which of several characters with the same sound is meant: it writes 章伟 where
the film shows 张伟, or 偉大 for 伟大. Compared by sound such places agree, and what is left is worth a look.
The library pypinyin knows the sounds of Chinese characters, simplified and traditional. It is not required:
without it, or in another language, the characters themselves are compared.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable

from .languages import Language
from .system import helpful_library

LIBRARY = "pypinyin"
CHARACTERS = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff]+")
OLD_ENCODINGS = {"Hans": ("gb2312", "big5"), "Hant": ("big5", "gb2312")}       # (of this script, of the other)

Sounds = Callable[[str], dict[int, str]]


def is_chinese(lang: Language | None) -> bool:
    return bool(lang) and lang.code.split("-")[0] == "zh"


def sounds_of(lang: Language | None) -> Sounds | None:
    """Tones are left out, because recognition mixes them up, too. The neighbours of a character decide between
    two readings."""
    pypinyin = helpful_library(LIBRARY) if is_chinese(lang) else None
    if not pypinyin:
        return None

    def sounds(text: str) -> dict[int, str]:
        found = {}
        for run in CHARACTERS.finditer(text):
            read = pypinyin.lazy_pinyin(run[0])
            if len(read) != len(run[0]):                    # unknown characters are returned in one piece
                read = [pypinyin.lazy_pinyin(character)[0] for character in run[0]]
            found.update(enumerate(read, run.start()))
        return found
    return sounds


def letters(text: str, sounds: Sounds | None = None) -> str:
    """"Lucía, ¿qué tal?" -> "luciaquetal"; with sounds, "张伟！" -> "zhangwei"."""
    known = sounds(text) if sounds else {}
    spelled = "".join(known.get(place, character) for place, character in enumerate(text))
    plain = unicodedata.normalize("NFKD", spelled).casefold()
    return "".join(character for character in plain if character.isalnum())


def in_other_script(text: str, lang: Language) -> bool:
    """Whether some character exists only in the other way of writing Chinese. The old encodings tell: each has
    the characters of one script."""
    if lang.script not in OLD_ENCODINGS:
        return False

    def has(encoding: str, character: str) -> bool:
        return bool(character.encode(encoding, "ignore"))

    own, other = OLD_ENCODINGS[lang.script]
    return any(has(other, character) and not has(own, character) for character in "".join(CHARACTERS.findall(text)))
