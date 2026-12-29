"""languages.py -- what the tools need to know about a language: codes, reading speed, line breaking, fonts.

The data is in `languages.json`; a new language is one new line there, with no change to the code.

  language("ja")  language("jpn")  language("pt-BR")    -> Language; find_language gives None if unknown
  language_of_file("movie.de.srt")                       -> German, or None
  main_script("你好 hello")                               -> "Hani", the writing system that dominates
  text_length(text, lang)                                characters the viewer has to read
  wrap(text, lang)                                       line breaks that follow the habits of the language
  words(text)                                            words; single characters in scripts without spaces
  syllables(text, lang)                                  approximate number of syllables
"""
from __future__ import annotations

import functools
import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .subtitles import plain_text
from .system import fail

TABLE_FILE = Path(__file__).with_name("languages.json")
TABLE = json.loads(TABLE_FILE.read_text(encoding="utf-8"))

SCRIPTS_WITHOUT_SPACES = ("Hani", "Kana", "Thai")
ONE_SYLLABLE_PER_CHARACTER = ("Hani", "Kana", "Hang")
KANJI_SYLLABLES = 1.8                                        # Japanese reads a Chinese character with more than one
WITHOUT_VOWELS = ("Arab", "Hebr")                            # scripts that leave out most vowels...
LETTERS_PER_SYLLABLE = 2.5                                   # ...so there a syllable has about so many letters
# East Asian typography: characters that must not begin, or must not end, a line
NOT_AT_LINE_START = "、。，．,.!?！？:;：；…‥・·)）]］}｝」』】〉》”’ー々ぁぃぅぇぉっゃゅょァィゥェォッャュョ"
NOT_AT_LINE_END = "(（[［{｛「『【〈《“‘"
PUNCTUATION = ".,;:!?…—–-„“”\"'«»()¿¡"

SCRIPT_RANGES = [                                            # (first character, last character, script)
    (0x3040, 0x30FF, "Kana"), (0x31F0, 0x31FF, "Kana"), (0xFF66, 0xFF9F, "Kana"),
    (0x3400, 0x4DBF, "Hani"), (0x4E00, 0x9FFF, "Hani"), (0xF900, 0xFAFF, "Hani"), (0x20000, 0x323AF, "Hani"),
    (0xAC00, 0xD7AF, "Hang"), (0x1100, 0x11FF, "Hang"), (0x3130, 0x318F, "Hang"),
    (0x0400, 0x052F, "Cyrl"), (0x0370, 0x03FF, "Grek"), (0x1F00, 0x1FFF, "Grek"),
    (0x0590, 0x05FF, "Hebr"), (0x0600, 0x06FF, "Arab"), (0x0750, 0x077F, "Arab"), (0xFB50, 0xFEFF, "Arab"),
    (0x0900, 0x097F, "Deva"), (0x0980, 0x09FF, "Beng"), (0x0B80, 0x0BFF, "Taml"), (0x0C00, 0x0C7F, "Telu"),
    (0x0E00, 0x0E7F, "Thai"),
]
# scripts that may appear in a text of a language whose own script has a combined name
MEMBERS = {"Hans": {"Hani"}, "Hant": {"Hani"}, "Jpan": {"Hani", "Kana"}, "Kore": {"Hang", "Hani"}}


# ---------------------------------------------------------------- the language table

@dataclass(frozen=True)
class Language:
    """One line of `languages.json` ("about" in that file explains the fields)."""
    code: str
    name: str
    native: str
    iso3: str
    script: str
    line: int
    reading: float
    speaking: float
    iso3b: str = ""
    ocr: dict = field(default_factory=dict)
    aliases: tuple = ()
    no_line_end: frozenset = frozenset()
    no_line_start: frozenset = frozenset()

    @property
    def fonts(self) -> list[str]:
        """Font names that contain this script, best first."""
        return TABLE["scripts"][self.script]["fonts"]

    @property
    def character_width(self) -> float:
        """Average width of a character as a part of the font size."""
        return TABLE["scripts"][self.script]["width"]

    @property
    def right_to_left(self) -> bool:
        return TABLE["scripts"][self.script].get("rtl", False)

    @property
    def longest_line(self) -> int:
        """A line may be this long when that saves a whole line: a character or two more disturb less than a
        third line."""
        return self.line + max(1, self.line // 20)

    def track_code(self, path: str | Path) -> str:
        """Three-letter code for a track: MKV and MP4 follow two different variants of the standard."""
        is_mp4 = str(path).lower().endswith((".mp4", ".m4v", ".m4a", ".mov"))
        return self.iso3 if is_mp4 else (self.iso3b or self.iso3)


def _from_table(code: str) -> Language:
    data = dict(TABLE["languages"][code])
    for key in ("no_line_end", "no_line_start"):
        data[key] = frozenset(data.get(key, "").split())
    data["aliases"] = tuple(data.get("aliases", ()))
    return Language(code=code, **data)


@functools.lru_cache(maxsize=None)
def find_language(text: str) -> Language | None:
    """A language from any usual spelling: "ja", "jpn", "ja-JP", "Japanese", "日本語". None if it is unknown."""
    wanted = text.strip().lower().replace("_", "-")
    for code in TABLE["languages"]:
        found = _from_table(code)
        names = {code, found.iso3, found.iso3b, found.name, found.native, *found.aliases}
        if wanted in {name.lower() for name in names if name}:
            return found
    with_region = re.fullmatch(r"([a-z]{2,3})-([a-z]{2}|[a-z]{4}|\d{3})", wanted)       # "en-GB", "es-419"
    return find_language(with_region[1]) if with_region else None


def language(text: str) -> Language:
    """The same, but an unknown language stops the program with a message."""
    return find_language(text) or fail(
        f"Unknown language \"{text}\". Known codes: {', '.join(TABLE['languages'])}.\n"
        f"To add a language, add one line to {TABLE_FILE}")


def language_of_file(path: str | Path) -> Language | None:
    """What the name of a file says: "movie.de.srt" and "movie.de.forced.srt" -> German, "movie.srt" -> None."""
    parts = Path(path).name.split(".")[1:-1]
    return next(filter(None, map(find_language, reversed(parts[-2:]))), None)


# ---------------------------------------------------------------- scripts and length

def script_of(character: str) -> str:
    """Writing system of one character: "Latn", "Hani", "Kana", "Cyrl"…; empty for digits, spaces, punctuation."""
    if character in "々〇":                                   # a sign of repetition and a zero, both used as letters
        return "Hani"
    if not character.isalpha() and unicodedata.category(character)[0] != "M":
        return ""
    code = ord(character)
    return next((script for first, last, script in SCRIPT_RANGES if first <= code <= last), "Latn")


def main_script(text: str) -> str:
    """The script with most characters. Japanese shows itself by kana, so a quarter of it is enough."""
    counts: dict[str, int] = {}
    for character in text:
        script = script_of(character)
        if script:
            counts[script] = counts.get(script, 0) + 1
    if not counts:
        return ""
    if counts.get("Kana", 0) * 3 >= counts.get("Hani", 0) > 0:
        return "Kana"
    return max(counts, key=counts.get)


def matches_language(text: str, lang: Language) -> bool:
    """Whether the text is written in the script of the language (separates bilingual subtitles, for example)."""
    script = main_script(text)
    return not script or script in MEMBERS.get(lang.script, {lang.script})


def text_length(text: str, lang: Language | None = None) -> float:
    """Characters to read: no markup, a line break counts as a space, combining marks take no room.

    Give the language when comparing with its limits: in Chinese, Japanese and Korean, narrow characters
    (Latin letters, digits, spaces, narrow punctuation) count as half."""
    clean = re.sub(r"\s+", " ", plain_text(text))
    visible = [character for character in clean if unicodedata.category(character) not in ("Mn", "Me", "Cf")]
    if lang and lang.script in MEMBERS:
        return sum(1 if unicodedata.east_asian_width(character) in "WF" else 0.5 for character in visible)
    return len(visible)


def words(text: str) -> list[str]:
    """Lowercase words without punctuation; in scripts without spaces every character is its own item.

    Meant for comparing two versions of a text, in any language. Accents and vowel signs that are characters
    of their own belong to the word, and an apostrophe inside a word is always the straight one."""
    clean = unicodedata.normalize("NFC", plain_text(text).lower()).replace("’", "'")
    result, current = [], ""
    for character, following in zip(clean, clean[1:] + " "):
        if script_of(character) in SCRIPTS_WITHOUT_SPACES:
            result += [current, character] if current else [character]
            current = ""
        elif character.isalnum() or (current and unicodedata.category(character)[0] == "M"):
            current += character
        elif character == "'" and current and following.isalnum():
            current += character
        elif current:
            result.append(current)
            current = ""
    return result + [current] if current else result


def syllables(text: str, lang: Language | None = None) -> int:
    """Approximate syllables: one per Chinese character, kana or hangul block, vowel groups in alphabets."""
    count = 0.0
    kanji = KANJI_SYLLABLES if lang and lang.code == "ja" else 1
    for word in re.findall(r"[^\W\d_]+", plain_text(text)):
        scripts = [script_of(character) for character in word]
        count += sum(kanji if script == "Hani" else 1 for script in scripts if script in ONE_SYLLABLE_PER_CHARACTER)
        rest = "".join(c for c, script in zip(word, scripts) if script not in ONE_SYLLABLE_PER_CHARACTER)
        if rest.isupper() and 2 <= len(rest) <= 5:            # an abbreviation read letter by letter
            count += len(rest)
        elif rest and scripts[0] in WITHOUT_VOWELS:
            count += max(1, len(rest) / LETTERS_PER_SYLLABLE)
        elif rest:
            letters = "".join(c for c in unicodedata.normalize("NFD", rest.lower()) if not unicodedata.combining(c))
            vowels = len(re.findall(r"[aeiouyаеёиоуыэюяіїєαεηιουω]+", letters))
            count += vowels or max(1, len(rest) / LETTERS_PER_SYLLABLE)         # another alphabet, or "hmm"
    return round(count)


# ---------------------------------------------------------------- line breaking

def _break_points(text: str) -> list[int]:
    """Where a line may break: at spaces and, in East Asian scripts, also between characters."""
    points = []
    for i in range(1, len(text)):
        before, after = text[i - 1], text[i]
        if before == " ":
            points.append(i)
        elif after != " " and {script_of(before), script_of(after)} & {"Hani", "Kana"}:
            if after not in NOT_AT_LINE_START and before not in NOT_AT_LINE_END:
                points.append(i)
    return points


def _break_penalty(text: str, point: int, lang: Language) -> float:
    """How bad it is to break here: names stay together, no preposition is left hanging at the end of a line."""
    before, after = text[:point].rstrip(), text[point:]
    last_word, next_word = before.split()[-1], after.split()[0]
    penalty = 0
    if before[-1] in ".,;:!?…—、。，！？；：":
        penalty -= 12                                        # after punctuation a break feels most natural
    elif last_word[:1].isupper() and next_word[:1].isupper():
        penalty += 30                                        # first name and surname
    if last_word.lower().strip(PUNCTUATION) in lang.no_line_end:
        penalty += 25
    if next_word.lower().strip(PUNCTUATION) in lang.no_line_start:
        penalty += 25
    return penalty


def _fewest_lines(text: str, points: list[int], line: int, lang: Language) -> int:
    """Number of lines when every line takes as much as it can."""
    count, start = 1, 0
    for point, following in zip(points, points[1:] + [len(text)]):
        if text_length(text[start:following], lang) > line and point > start:
            count, start = count + 1, point
    return count


def wrap(text: str, lang: Language, line: int | None = None) -> str:
    """Break the text into as few lines of at most `line` characters as possible, evenly and in good places.

    Manual breaks (\\n) stay as they are. A text that needs too many lines is not cut: the final check
    reports it, because only a translator can shorten it."""
    longest = line or lang.longest_line
    line = line or lang.line
    if "\n" in text or text_length(text, lang) <= line:
        return text
    points = _break_points(text)
    count = _fewest_lines(text, points, line, lang)
    if count > 2 and _fewest_lines(text, points, longest, lang) < count:
        count, line = count - 1, longest
    even = text_length(text, lang) / count

    @functools.lru_cache(maxsize=None)
    def best(start: int, lines_left: int) -> tuple[float, tuple[int, ...]]:
        """Cheapest way to break the rest of the text: (cost, positions of the breaks)."""
        length = text_length(text[start:], lang)
        if lines_left == 1:
            return abs(length - even) + 1000 * max(0, length - line), ()
        options = []
        for point in points:
            if point > start:
                length = text_length(text[start:point], lang)
                cost = abs(length - even) + 1000 * max(0, length - line) + _break_penalty(text, point, lang)
                rest_cost, rest = best(point, lines_left - 1)
                options.append((cost + rest_cost, (point, *rest)))
        return min(options, default=(1e9, ()))

    ends = [*best(0, count)[1], len(text)]
    return "\n".join(text[a:b].strip() for a, b in zip([0, *ends], ends))
