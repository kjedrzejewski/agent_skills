"""opinions.py -- what does a subtitle say? Readers look at its averaged picture, and the best text is chosen.

One reader is easily wrong and sure of it, but a wrong reading seldom comes out the same twice. So every
subtitle gets several opinions: the first reader sees the averaged picture in two sizes, single frames have
been read before, and a second reader, if there is one, is an independent witness."""
from __future__ import annotations

from dataclasses import dataclass, replace

from common.languages import Language, matches_language
from common.system import Progress

from .found import Found, enlarge, from_png
from .lines import fit_lookalikes, foreign_characters, has_stray_letters, lines_of, normal, same_letters

SIZES = (1.5, 1.0)          # sizes in which the first reader sees the averaged picture
READ_AT_ONCE = 32           # averaged pictures between two progress lines
SINGLE_FRAMES = "single frames"         # source of an opinion that does not come from the averaged picture


@dataclass
class Opinion:
    """What a reader saw, in single frames or in the averaged picture."""
    reader: str
    source: str
    text: str
    confidence: float
    certainty: float                # the same on a scale common to all readers: 0 = often wrong, 1 = certain


@dataclass
class Choice:
    """The text that was chosen, and how much the opinions agreed."""
    text: str = ""
    readers: int = 0                # number of different readers that saw this text
    variants: int = 0               # number of different texts that were seen


# ---------------------------------------------------------------- asking the readers

def ask_first_reader(found: list[Found], ocr) -> list[list[Opinion]]:
    """Opinions about every subtitle, in the order in which their punctuation is trusted."""
    opinions = [list(row) for row in zip(*(ask(found, ocr, size) for size in SIZES))]
    for one, said in zip(found, opinions):
        if one.text:
            said.append(Opinion(ocr.name, SINGLE_FRAMES, one.text, one.confidence,
                                ocr.certainty(one.confidence)))
    return opinions


def ask(found: list[Found], ocr, size: float = 1.0) -> list[Opinion]:
    """One opinion about every subtitle, from its averaged picture."""
    progress = Progress(f"reading the averaged pictures ({ocr.name})", len(found))
    opinions = []
    for first in range(0, len(found), READ_AT_ONCE):
        pictures = [enlarge(from_png(one.picture), size) for one in found[first:first + READ_AT_ONCE]]
        for readings in ocr.read(pictures):
            lines = lines_of(readings, gap=float("inf"))
            text = "\n".join(line.text for line in lines)
            confidence = min((line.confidence for line in lines), default=0.0)
            opinions.append(Opinion(ocr.name, f"average ×{size:g}", text, confidence,
                                    ocr.certainty(confidence)))
        progress.update(first + len(pictures))
    return opinions


# ---------------------------------------------------------------- choosing the text

def choose_text(opinions: list[Opinion], languages: list[Language]) -> Choice:
    """Choose line by line: in bilingual subtitles each reader has its own strong language."""
    opinions = [opinion for opinion in opinions if normal(opinion.text)]
    if not opinions:
        return Choice()
    if len({opinion.text.count("\n") for opinion in opinions}) > 1:
        return _choose(opinions, languages)                 # the readers do not even agree on the lines
    rows = zip(*(opinion.text.split("\n") for opinion in opinions))
    lines = [_choose([replace(opinion, text=text) for opinion, text in zip(opinions, row)], languages)
             for row in rows]
    return Choice("\n".join(line.text for line in lines), min(line.readers for line in lines),
                  max(line.variants for line in lines))


def _choose(opinions: list[Opinion], languages: list[Language]) -> Choice:
    """The text that two different readers saw. If there is none, each reader has its favourite, the text it
    saw most often, and the more certain reader wins; if both are equally certain, the first one."""
    lang = language_of(opinions[0].text, languages)
    groups: list[list[Opinion]] = []                        # opinions that mean the same text
    for opinion in opinions:
        group = next((group for group in groups if same_letters(group[0].text, opinion.text, lang)), None)
        if group:
            group.append(opinion)
        else:
            groups.append([opinion])
    agreed = [group for group in groups if len({opinion.reader for opinion in group}) > 1]
    favourites = [max((group for group in groups if group[0].reader == reader),
                      key=lambda group: _votes(group, opinions))
                  for reader in dict.fromkeys(group[0].reader for group in groups)]
    best = max(agreed or favourites, key=lambda group: max(opinion.certainty for opinion in group))
    text = min(best, key=lambda opinion: len(foreign_characters(opinion.text, lang))).text
    if lang.code == "ja":
        text = fit_lookalikes(text)
    return Choice(text, len({opinion.reader for opinion in best}), len(groups))


def _votes(group: list[Opinion], opinions: list[Opinion]) -> tuple[bool, int, float]:
    """How often one reader saw this text. It misses a letter more often than it invents one, so a fuller
    reading also gets the votes of the shorter ones it contains, unless the extra letter is a stray one."""
    text = group[0].text
    contained = [opinion for opinion in opinions if opinion.reader == group[0].reader
                 and normal(opinion.text) in normal(text)]
    return not has_stray_letters(text), len(contained), max(opinion.certainty for opinion in group)


def language_of(text: str, languages: list[Language]) -> Language:
    """The language whose script the text is written in."""
    return next((lang for lang in languages if matches_language(text, lang)), languages[0])
