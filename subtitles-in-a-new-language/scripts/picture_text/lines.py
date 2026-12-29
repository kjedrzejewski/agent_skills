"""lines.py -- puts the readings of one picture together into lines of text, and compares texts."""
from __future__ import annotations

import difflib
import unicodedata
from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from common.languages import SCRIPTS_WITHOUT_SPACES, Language, main_script, script_of

RIGHT_TO_LEFT = ("Arab", "Hebr")
EAST_ASIAN = ("Hani", "Kana", "Hang")
SAME_SIZE = 1.8             # pieces of one line differ in height by less than this factor (a and g)
WIDE_SPACE = 0.6            # part of the letter height; a wider gap is a space even in scripts without spaces
WIDE_GAP = 0.4              # part of the letter width; a wider gap between Chinese characters is a space
FULLER_READING = 0.25       # part of the votes that is enough for a reading that contains the winning one

# Japanese characters that look the same in two scripts: katakana first, then kanji or hiragana. Pairs that
# not even the neighbours can tell apart (ー and 一, ニ and 二) are left out, so that they get reported.
LOOKALIKES = ("ロ口", "カ力", "タ夕", "ト卜", "エ工", "ハ八", "オ才", "ヘへ", "ベべ", "ペぺ")
# The classic encoding of a language has the characters it uses and not their variants from other languages:
# GB 2312 has 强 but not 強, Big5 the other way round. Readers confuse such variants.
CHARACTER_SETS = {"zh": "gb2312", "zh-Hant": "big5", "yue": "big5hkscs", "ja": "shift_jis", "ko": "euc_kr"}

Box = tuple[float, float, float, float]             # left, top, right, bottom


@dataclass
class Line:
    """One line of text in a picture."""
    text: str
    confidence: float
    box: Box

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]


def around(boxes: list[Box]) -> Box:
    """The smallest box that contains all the boxes."""
    lefts, tops, rights, bottoms = zip(*boxes)
    return min(lefts), min(tops), max(rights), max(bottoms)


# ---------------------------------------------------------------- from readings to lines

def lines_of(readings: list, gap: float) -> list[Line]:
    """Join readings that stand next to each other. A gap wider than `gap` pixels separates two texts:
    a second speaker, a song at the side, a badge."""
    rows: list[list[Line]] = []
    for reading in sorted(readings, key=lambda r: r.y0 + r.y1):
        line = Line(_tidy(reading.text), reading.confidence, (reading.x0, reading.y0, reading.x1, reading.y1))
        if not normal(line.text):
            continue
        row = next((row for row in rows if _in_one_row(row[-1], line)), None)
        if row:
            row.append(line)
        else:
            rows.append([line])
    return [line for row in rows for line in _join_row(row, gap)]


def _in_one_row(a: Line, b: Line) -> bool:
    """At the same height and of about the same size; a small caption next to a large name is another text."""
    shared = min(a.box[3], b.box[3]) - max(a.box[1], b.box[1])
    smaller, larger = sorted((a.height, b.height))
    return shared > 0.5 * smaller and larger < SAME_SIZE * smaller


def _join_row(row: list[Line], gap: float) -> list[Line]:
    """Pieces of one row from left to right, joined into one line wherever the gap is small."""
    row.sort(key=lambda line: line.box[0])
    joined = [row[0]]
    for piece in row[1:]:
        last = joined[-1]
        space = piece.box[0] - last.box[2]
        if space > gap:
            joined.append(piece)
            continue
        from_right = main_script(last.text + piece.text) in RIGHT_TO_LEFT
        first, second = (piece, last) if from_right else (last, piece)
        between = _space_between(first.text, second.text, space / max(1.0, last.height))
        joined[-1] = Line(first.text + between + second.text, min(last.confidence, piece.confidence),
                          around([last.box, piece.box]))
    return joined


def _space_between(left: str, right: str, width: float) -> str:
    """Scripts without spaces get one only at a wide gap; their punctuation brings its own."""
    if main_script(left + right) not in SCRIPTS_WITHOUT_SPACES:
        return " "
    return " " if width > WIDE_SPACE and left[-1].isalnum() else ""


def _tidy(text: str) -> str:
    """Single spaces, and ordinary punctuation in text that is not East Asian: readers mix up "?" and "？"."""
    text = " ".join(text.split())
    if main_script(text) not in ("Hani", "Kana"):
        text = "".join(chr(ord(c) - 0xFEE0) if "！" <= c <= "～" else c for c in text)
    return text


def restore_spaces(text: str, picture: np.ndarray) -> str:
    """Put back the spaces between Chinese characters that some readers leave out.

    Such a space separates two phrases, like a comma. All these characters have the same width, so a wide gap
    in the picture shows it, and the distance from the left edge tells after which character it stands."""
    if len(text) < 2 or any(script_of(character) != "Hani" for character in text):
        return text
    columns = _columns_with_letters(picture)
    gaps = np.diff(columns)
    width = (columns[-1] - columns[0]) / len(text)
    for _ in range(3):                              # the spaces found so far do not belong to the characters
        wide = np.flatnonzero(gaps > WIDE_GAP * width)
        width = (columns[-1] - columns[0] - (gaps[wide] - 0.1 * width).sum()) / len(text)
    characters, before = list(text), 0.0
    for inserted, gap in enumerate(wide):
        place = round((columns[gap] - columns[0] - before) / width)
        if 0 < place < len(text):
            characters.insert(place + inserted, " ")
        before += gaps[gap] - 0.1 * width
    return "".join(characters)


def _columns_with_letters(picture: np.ndarray) -> np.ndarray:
    """Columns of pixels in which a letter has an edge; the blurred background has only weak ones."""
    gray = (picture[..., 1] if picture.ndim == 3 else picture).astype(np.int16)
    edges = np.zeros(gray.shape, np.int16)
    edges[:, 1:] = np.abs(np.diff(gray, axis=1))
    edges[1:] = np.maximum(edges[1:], np.abs(np.diff(gray, axis=0)))
    strongest = edges.max(0)
    return np.flatnonzero(strongest > 0.35 * np.percentile(strongest, 95))


# ---------------------------------------------------------------- comparing texts

def normal(text: str) -> str:
    """Letters and digits alone, in lower case: readers differ in punctuation and spaces without a reason."""
    return "".join(character for character in unicodedata.normalize("NFKC", text).casefold()
                   if character.isalnum() or unicodedata.category(character)[0] == "M")


def similarity(a: str, b: str) -> float:
    """0 = nothing in common, 1 = the same letters in the same order."""
    return difflib.SequenceMatcher(None, normal(a), normal(b), autojunk=False).ratio()


def has_stray_letters(text: str) -> bool:
    """Whether a line in an alphabet has a few East Asian characters: patterns in the film read as letters."""
    scripts = [script_of(character) for character in text]
    strays = sum(script in EAST_ASIAN for script in scripts)
    return 0 < strays < 0.2 * sum(map(bool, scripts))


def foreign_characters(text: str, lang: Language) -> str:
    """Characters that are not used in this language; none for languages without such variants."""
    encoding = CHARACTER_SETS.get(lang.code)
    return "".join(c for c in normal(text) if not c.encode(encoding, "ignore")) if encoding else ""


def same_letters(a: str, b: str, lang: Language) -> bool:
    """Whether two readings mean the same letters: equal, or different only where the characters look alike or
    where one of them is not used in the language at all."""
    alike = {ord(katakana): other for katakana, other in LOOKALIKES}
    a, b = normal(a).translate(alike), normal(b).translate(alike)
    return a == b or (len(a) == len(b) and all(
        x == y or len(foreign_characters(x + y, lang)) == 1 for x, y in zip(a, b)))


def fit_lookalikes(text: str) -> str:
    """Choose between characters that look the same by their neighbours: キ口です -> キロです; パン工場 stays."""
    fitted = list(text)
    for i, character in enumerate(text):
        pair = next((pair for pair in LOOKALIKES if character in pair), None)
        if not pair:
            continue
        before, after = text[i - 1:i] if i else "", text[i + 1:i + 2]
        if _is_kanji(pair[1]):
            beside_katakana = _is_katakana(before) or _is_katakana(after)
            katakana = beside_katakana and not (_is_kanji(before) or _is_kanji(after))
        else:                                       # へ after a word is a particle
            katakana = _is_katakana(after)
        fitted[i] = pair[0] if katakana else pair[1]
    return "".join(fitted)


def _is_katakana(character: str) -> bool:
    return "ァ" <= character <= "ヿ"


def _is_kanji(character: str) -> bool:
    return bool(character) and script_of(character) == "Hani"


def vote(readings: list[Line]) -> tuple[str, float]:
    """The text that most readings agree on, and its best confidence.

    Surer readings count more. A reader misses a piece of a line more often than it invents one, so a fuller
    reading wins over a shorter one that it contains."""
    weights: dict[str, float] = defaultdict(float)
    for reading in readings:
        weights[normal(reading.text)] += reading.confidence + 0.01
    winner = max(weights, key=weights.get)
    enough = FULLER_READING * sum(weights.values())
    fuller = [text for text, weight in weights.items()
              if winner in text and weight >= enough and not has_stray_letters(text)]
    winner = max([winner, *fuller], key=len)
    same = [reading for reading in readings if normal(reading.text) == winner]
    spellings: dict[str, float] = defaultdict(float)            # they differ in punctuation and spaces
    for reading in same:
        spellings[reading.text] += reading.confidence + 0.01
    return max(spellings, key=spellings.get), max(reading.confidence for reading in same)
