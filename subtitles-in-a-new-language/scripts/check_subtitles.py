#!/usr/bin/env python3
r"""check_subtitles.py -- the last check of finished subtitles: mistakes that a program can find.

Usage:
  check_subtitles.py movie.de.srt --lang de --source movie.ja.srt
  check_subtitles.py movie.de.srt --lang de --source movie.ja.srt --cues cues.json --video movie.mkv
  check_subtitles.py movie.fr.srt --lang fr                  only the form, without comparing with the source
  check_subtitles.py movie.de.srt --lang de --all            every place, not only the first ones of a kind

Output: ERRORS, which have to be corrected, and WARNINGS, which need a look and may be all right; every kind
of problem with its places, the most serious first. Exit code 1 when there are errors, otherwise 0.

What is checked:
  the file        numbering, unreadable times, order, empty subtitles, text cut off by an empty line
  the source      every subtitle is there and has the same time; untranslated text; numbers; a text far too
                  short or too long; the same translation twice; translations that have slipped by one place
  the text        letters of a foreign script, wrong encoding, remains of tables ("\n", "||"), open markup
  the viewer      reading speed, length and number of lines, very short subtitles, overlaps, end of the film
Cards and other text from the picture may be longer than dialogue. The program knows them only from --cues.
"""
from __future__ import annotations

import argparse
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from common.languages import (MEMBERS, SCRIPTS_WITHOUT_SPACES, Language, language, main_script, script_of,
                              syllables, text_length, words)
from common.media import clock, duration
from common.subtitles import Subtitle, plain_text, position_of, read_subtitles, read_text
from common.system import fail, setup_console
from cue_parts.cue_file import PICTURE_KINDS, as_field, load

ERROR, WARNING = "ERRORS", "WARNINGS"
SAME_TIME = 0.05            # s; rounding in file formats is smaller than this
LONGER = 1.05               # s; a translation may stay on the screen this much longer than the original
TOO_FAST = 1.5              # times the comfortable reading speed; beyond this many viewers miss the end
SHORTEST = 0.5              # s; a shorter subtitle is a flash
MOST_LINES = 2
MOST_LINES_IN_PICTURE = 4   # a card is shown longer and holds more
AT_THE_END = 0.5            # s; a subtitle may outlast the film by this much
PLACES_SHOWN = 10           # of every kind of problem, unless --all is given

# Lines that have slipped: the lengths of originals and translations go together. When they do not, but would
# if every translation stood one place further on, the translations have moved.
WINDOW = 15                         # subtitles compared at a time
SLIPPED, IN_PLACE = 0.7, 0.3        # correlation one place further on is above, at the right place below this

WRONG_ENCODING = re.compile(r"\ufffd|Ã[\x80-\xbf¤¶¼Ÿ©¨]|â€|Â[\xa0-\xbf]|Ð[\x80-\xbf]|ï¿½")
REMAINS = re.compile(r"\\[nNh]|\|\||‖|^\s*#?\d+\s*\|\s|^```")
NUMBER = re.compile(r"\d+(?:[.,\u00a0 ]\d+)*")
EAST_ASIAN_UNIT = re.compile(r"\d\s*[十百千万萬亿億兆만억조]")      # "3億" may rightly become "300 million"


@dataclass
class Problem:
    severity: str
    kind: str
    subtitle: Subtitle | None = None
    detail: str = ""
    weight: float = 0.0                     # the greater, the earlier in the list


@dataclass
class Material:
    """What is checked, and everything known for comparison."""
    subtitles: list[Subtitle]
    lang: Language
    source: dict[int, Subtitle] = field(default_factory=dict)       # place in `subtitles` -> original
    kinds: dict[int, str] = field(default_factory=dict)             # number of the subtitle -> kind of cue
    film_length: float | None = None

    def is_from_picture(self, subtitle: Subtitle) -> bool:
        return self.kinds.get(subtitle.number, "dialogue") in PICTURE_KINDS

    def pairs(self) -> list[tuple[int, Subtitle, Subtitle]]:
        """(place, original, translation) wherever both exist."""
        return [(i, self.source[i], s) for i, s in enumerate(self.subtitles) if i in self.source]


# ---------------------------------------------------------------- the file itself

def read_strictly(path: Path) -> tuple[list[Subtitle], list[Problem]]:
    """Subtitles exactly as the file has them. Players skip faulty blocks silently; here they are problems."""
    if path.suffix.lower() != ".srt":
        return read_subtitles(path), []
    if not path.is_file():
        fail(f"No such file: {path}")
    subtitles: list[Subtitle] = []
    problems: list[Problem] = []
    time = r"(\d+):(\d\d):(\d\d)[,.](\d{3})"
    for block in re.split(r"\n[ \t]*\n", read_text(path).strip("\n")):
        lines = block.strip("\n").split("\n")
        place = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if place is None:
            if block.strip():
                problems.append(Problem(ERROR, "Text without a time (an empty line inside a subtitle?)",
                                        subtitles[-1] if subtitles else None,
                                        f"after this subtitle: \"{as_field(block.strip())[:60]}\""))
            continue
        times = re.fullmatch(rf"\s*{time}\s*-->\s*{time}\s*.*", lines[place])
        number = lines[place - 1].strip() if place else ""
        text = "\n".join(lines[place + 1:]).strip()
        if not times:
            problems.append(Problem(ERROR, "Unreadable time", None, f"\"{number}\": {lines[place].strip()}"))
            continue
        h1, m1, s1, t1, h2, m2, s2, t2 = map(int, times.groups())
        subtitle = Subtitle(h1 * 3600 + m1 * 60 + s1 + t1 / 1000, h2 * 3600 + m2 * 60 + s2 + t2 / 1000, text,
                            position=position_of(text), number=len(subtitles) + 1)
        if number != str(subtitle.number):
            problems.append(Problem(ERROR, "Wrong numbering", subtitle, f"has the number \"{number}\""))
            subtitle.number = int(number) if number.isdigit() else subtitle.number
        subtitles.append(subtitle)
    return subtitles, _only_first_slip(subtitles, problems)


def _only_first_slip(subtitles: list[Subtitle], problems: list[Problem]) -> list[Problem]:
    """One missing number makes all later ones wrong; it is enough to report the first."""
    wrong = [p for p in problems if p.kind == "Wrong numbering"]
    if len(wrong) <= PLACES_SHOWN:
        return problems
    wrong[0].detail += "; from here on the numbers do not match the places"
    for place, subtitle in enumerate(subtitles, 1):
        subtitle.number = place
    return [p for p in problems if p not in wrong[1:]]


def check_order(material: Material) -> Iterator[Problem]:
    """Every subtitle has a text and a time, one after another."""
    previous = None
    for s in material.subtitles:
        if not plain_text(s.text):
            yield Problem(ERROR, "No text", s)
        if s.end <= s.start:
            yield Problem(ERROR, "Ends before it starts", s, f"{clock(s.start, 3)} - {clock(s.end, 3)}")
        if previous and s.start < previous.start:
            yield Problem(ERROR, "Not in order of time", s, f"starts before #{previous.number}")
        previous = s


# ---------------------------------------------------------------- comparison with the source

def pair_up(subtitles: list[Subtitle],
            originals: list[Subtitle]) -> tuple[dict[int, Subtitle], list[Problem]]:
    """Which original belongs to which subtitle: by place, or by time when one of the files has more."""
    problems: list[Problem] = []
    if len(subtitles) == len(originals):
        return dict(enumerate(originals)), problems
    problems.append(Problem(ERROR, "Different number of subtitles", None,
                            f"{len(subtitles)} here, {len(originals)} in the source"))
    pairs, i, j = {}, 0, 0
    while i < len(subtitles) or j < len(originals):
        here = subtitles[i].start if i < len(subtitles) else float("inf")
        there = originals[j].start if j < len(originals) else float("inf")
        if abs(here - there) <= SAME_TIME:
            pairs[i] = originals[j]
            i, j = i + 1, j + 1
        elif there < here:
            text = as_field(originals[j].text)
            problems.append(Problem(ERROR, "Missing", originals[j], f"in the source: {text}"))
            j += 1
        else:
            problems.append(Problem(ERROR, "Not in the source", subtitles[i], as_field(subtitles[i].text)))
            i += 1
    return pairs, problems


def check_times(material: Material) -> Iterator[Problem]:
    for _, original, s in material.pairs():
        late, longer = s.start - original.start, s.end - original.end
        if abs(late) > SAME_TIME:
            yield Problem(ERROR, "Another time than the source", s,
                          f"starts {abs(late):.2f} s {'later' if late > 0 else 'earlier'}", abs(late))
        elif longer < -SAME_TIME or longer > LONGER:
            yield Problem(ERROR, "Another time than the source", s,
                          f"ends {abs(longer):.2f} s {'later' if longer > 0 else 'earlier'}", abs(longer))


def _ordinary_words(text: str) -> list[str]:
    """Words that are no names: in small letters, or characters of a script without capitals."""
    return [word for word in re.findall(r"[^\W\d_]+", plain_text(text))
            if word == word.lower() and len(word) > 1]


def check_untranslated(material: Material) -> Iterator[Problem]:
    """The original left in place. Names, "OK" and the like are the same in many languages, and so are many
    short words in Chinese and Japanese. A sign may show another language than the one spoken in the film."""
    usual_script = main_script(" ".join(original.text for original in material.source.values()))
    for _, original, s in material.pairs():
        here = words(s.text)
        if here != words(original.text) or not _ordinary_words(original.text):
            continue
        script = main_script(original.text)
        if script != usual_script or script in SCRIPTS_WITHOUT_SPACES and len(here) < 4:
            continue
        severity = ERROR if len(here) >= 3 and not material.is_from_picture(s) else WARNING
        yield Problem(severity, "The same text as in the source", s, as_field(s.text), len(here))


def _numbers(text: str) -> set[str]:
    """Numbers without separators: "98,02" and "98.02" are the same."""
    found = (re.sub(r"\D", "", match) for match in NUMBER.findall(plain_text(text)))
    return {str(int(number)) for number in found if number}


def check_numbers(material: Material) -> Iterator[Problem]:
    """Digits on both sides that do not agree. A number written as a word is no mistake, nor is one that has
    moved to a neighbouring subtitle."""
    subtitles, last = material.subtitles, len(material.subtitles) - 1
    for i, original, s in material.pairs():
        wanted, found = _numbers(original.text), _numbers(s.text)
        if not wanted or not found or EAST_ASIAN_UNIT.search(original.text):
            continue
        near = range(max(0, i - 1), min(last, i + 1) + 1)
        here = set().union(*(_numbers(subtitles[k].text) for k in near))
        there = set().union(*(_numbers(material.source[k].text) for k in near if k in material.source))
        lost, new = ", ".join(sorted(wanted - here)), ", ".join(sorted(found - there))
        if lost and new:
            yield Problem(WARNING, "Other numbers than in the source", s,
                          f"{lost} in the source, {new} here: {as_field(s.text)}")


def check_lengths(material: Material) -> Iterator[Problem]:
    """A translation many times shorter or longer than usual: something is missing, or belongs elsewhere.
    Syllables are compared, because one Chinese character says as much as several letters."""
    lengths = [(s, syllables(original.text), syllables(s.text)) for _, original, s in material.pairs()]
    ratios = [here / there for _, there, here in lengths if there >= 4]
    if len(ratios) < 20:
        return
    usual = statistics.median(ratios)
    for s, there, here in lengths:
        expected = there * usual
        if expected >= 10 and 0 < here < expected / 4:
            yield Problem(WARNING, "Far shorter than the source", s, as_field(s.text), expected / here)
        elif here >= 16 and here > expected * 4:
            yield Problem(WARNING, "Far longer than the source", s, as_field(s.text), here / max(expected, 1))


def check_doubles(material: Material) -> Iterator[Problem]:
    """The same translation twice in a row, although the originals differ: one is in the wrong place."""
    pairs = material.pairs()
    for (_, first, before), (_, second, s) in zip(pairs, pairs[1:]):
        same = words(s.text) == words(before.text) and len(words(s.text)) >= 2
        if same and words(first.text) != words(second.text):
            yield Problem(WARNING, "The same translation twice in a row", s, as_field(s.text))


def _correlation(a: list[float], b: list[float]) -> float:
    try:
        return statistics.correlation(a, b)
    except statistics.StatisticsError:              # all lengths equal
        return 0.0


def check_slipped(material: Material) -> Iterator[Problem]:
    """Translations that have moved by one place: from some point on, subtitles show a neighbour's text."""
    pairs = material.pairs()
    there = [syllables(original.text) for _, original, _ in pairs]
    here = [syllables(s.text) for _, _, s in pairs]
    checked_until = 0
    for i in range(1, len(pairs) - WINDOW):
        originals = there[i:i + WINDOW]
        if i < checked_until or _correlation(originals, here[i:i + WINDOW]) >= IN_PLACE:
            continue
        for step, neighbour in ((-1, "before"), (1, "after")):
            if _correlation(originals, here[i + step:i + step + WINDOW]) > SLIPPED:
                checked_until = i + WINDOW
                last = pairs[i + WINDOW - 1][2].number
                yield Problem(WARNING, "Translations seem to have slipped by one place", pairs[i][2],
                              f"to #{last}: the right text may stand in the subtitle {neighbour}")


# ---------------------------------------------------------------- the text

def _foreign_letters(text: str, lang: Language) -> str:
    """Letters of a script the language does not use. Latin letters are at home everywhere (names, "DNA"), and
    a single Greek letter is a symbol."""
    own = MEMBERS.get(lang.script, {lang.script}) | {"Latn"}
    clean = re.sub(r"(?<![^\W\d_])[\u0370-\u03ff](?![^\W\d_])", "", plain_text(text))
    return "".join(dict.fromkeys(c for c in clean if script_of(c) not in own | {""} and c.isalpha()))


def check_script(material: Material) -> Iterator[Problem]:
    """Letters of another script: remains of the original, or look-alikes that break searching and voices."""
    lang = material.lang
    own = MEMBERS.get(lang.script, {lang.script})
    everything = " ".join(s.text for s in material.subtitles)
    script = main_script(plain_text(everything))
    if script and script not in own:
        yield Problem(ERROR, "Another script", None, f"most of the text is not in the script of {lang.name}")
        return
    for s in material.subtitles:
        foreign = _foreign_letters(s.text, lang)
        if foreign:
            yield Problem(ERROR, "Letters of another script", s, f"{foreign[:12]}   in: {as_field(s.text)}")


def check_remains(material: Material) -> Iterator[Problem]:
    for s in material.subtitles:
        text = plain_text(s.text)
        if WRONG_ENCODING.search(text):
            yield Problem(ERROR, "Wrong encoding", s, as_field(text))
        if REMAINS.search(text):
            yield Problem(ERROR, "Remains of a table or of another format", s, text.replace("\n", " / "))
        if re.search(r"\S {2,}\S| [,.](?:\s|$)", text):
            yield Problem(WARNING, "Double space, or a space before a comma or full stop", s, as_field(text))


def check_markup(material: Material) -> Iterator[Problem]:
    """An open tag shows as text or changes the style of everything that follows."""
    for s in material.subtitles:
        remarks = []
        for tag in ("i", "b", "u", "font"):
            opened = len(re.findall(rf"<{tag}\b[^>]*>", s.text, re.I))
            closed = len(re.findall(rf"</{tag}\s*>", s.text, re.I))
            if opened != closed:
                remarks.append(f"<{tag}> opened {opened} times, closed {closed} times")
        if re.search(r"\{[^{}]*\\[^{}]*$|^[^{}]*\\an?\d[^{}]*\}", s.text):
            remarks.append("a brace is missing")
        if re.search(r"</?(?:i|b|u|font)\b[^>]*$|<\s+/?(?:i|b|u|font)\b", s.text, re.I):
            remarks.append("a tag is damaged")
        if remarks:
            yield Problem(ERROR, "Open or damaged markup", s, f"{'; '.join(remarks)}: {as_field(s.text)}")


# ---------------------------------------------------------------- the viewer

def check_reading(material: Material) -> Iterator[Problem]:
    """Reading speed, lines and duration."""
    lang = material.lang
    for s in material.subtitles:
        text, seconds, from_picture = plain_text(s.text), s.end - s.start, material.is_from_picture(s)
        if not text or seconds <= 0:
            continue
        speed = text_length(text, lang) / seconds
        if speed > TOO_FAST * lang.reading and not from_picture:
            yield Problem(WARNING, f"Hardly readable (comfortable: {lang.reading:g} characters a second)", s,
                          f"{speed:.0f} a second: {as_field(text)}", speed)
        lines = text.split("\n")
        most = MOST_LINES_IN_PICTURE if from_picture else MOST_LINES
        if len(lines) > most:
            yield Problem(WARNING, "Too many lines", s, f"{len(lines)}: {as_field(text)}", len(lines))
        longest = max(text_length(line, lang) for line in lines)
        if longest > (2 * lang.line if from_picture else lang.longest_line):
            yield Problem(WARNING, f"Line longer than {lang.line} characters", s,
                          f"{longest:g}: {as_field(text)}", longest)
        if seconds < SHORTEST:
            yield Problem(WARNING, f"Shorter than {SHORTEST} s", s,
                          f"{seconds:.2f} s: {as_field(text)}", 1 / seconds)


def check_overlaps(material: Material) -> Iterator[Problem]:
    """Two texts in the same place at once. Right when two people speak together, but MP4 cannot show it."""
    for at_top in (False, True):
        row = [s for s in material.subtitles if (s.position >= 7) == at_top]
        for before, s in zip(row, row[1:]):
            together = min(before.end, s.end) - s.start
            if together > SAME_TIME:
                yield Problem(WARNING, "Two subtitles at once in the same place", s,
                              f"{together:.2f} s together with #{before.number}", together)


def check_film_end(material: Material) -> Iterator[Problem]:
    if material.film_length is None:
        return
    for s in material.subtitles:
        if s.start >= material.film_length:
            yield Problem(ERROR, "After the end of the film", s, clock(material.film_length, 1))
        elif s.end > material.film_length + AT_THE_END:
            yield Problem(WARNING, "Longer than the film", s, f"by {s.end - material.film_length:.1f} s")


# ---------------------------------------------------------------- the report

CHECKS = (check_order, check_times, check_untranslated, check_script, check_remains, check_markup,
          check_film_end, check_slipped, check_numbers, check_lengths, check_doubles, check_reading,
          check_overlaps)


def print_report(problems: list[Problem], places: int | None) -> None:
    """Problems of one kind together, with the most serious places first."""
    for severity in (ERROR, WARNING):
        chosen = [p for p in problems if p.severity == severity]
        print(f"\n{severity}: {len(chosen) or 'none'}")
        for kind in dict.fromkeys(p.kind for p in chosen):
            same = sorted((p for p in chosen if p.kind == kind), key=lambda p: -p.weight)
            print(f"  {kind}: {len(same)}")
            for p in same[:places]:
                place = f"#{p.subtitle.number} {clock(p.subtitle.start, 1)}  " if p.subtitle else ""
                print(f"    {place}{p.detail}")
            if places and len(same) > places:
                print(f"    … and {len(same) - places} more (--all)")


def _read_source(options: argparse.Namespace) -> tuple[list[Subtitle], dict[int, str]]:
    """The originals and the kinds of the cues. Without --source the texts come from cues.json."""
    originals = read_strictly(Path(options.source))[0] if options.source else []
    if not options.cues:
        return originals, {}
    cues = load(options.cues)["cues"]
    kinds = {cue["n"]: cue["kind"] for cue in cues}
    return originals or [Subtitle(c["start"], c["end"], c["text"], number=c["n"]) for c in cues], kinds


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("translation", metavar="movie.de.srt")
    parser.add_argument("--lang", required=True, help="language of the subtitles, e.g. de")
    parser.add_argument("--source", metavar="FILE", help="subtitles in the language of the film, same times")
    parser.add_argument("--cues", metavar="cues.json", help="says which subtitles are text from the picture")
    parser.add_argument("--video", metavar="FILE", help="the film, to find subtitles after its end")
    parser.add_argument("--all", action="store_true",
                        help=f"show all places (default: {PLACES_SHOWN} of a kind)")
    options = parser.parse_args()

    lang = language(options.lang)
    subtitles, problems = read_strictly(Path(options.translation))
    if not subtitles and not problems:
        fail(f"There are no subtitles in {options.translation}")
    originals, kinds = _read_source(options)
    material = Material(subtitles, lang, kinds=kinds)
    if options.video:
        material.film_length = duration(options.video)
    if originals:
        material.source, more = pair_up(subtitles, originals)
        problems += more
    for check in CHECKS:
        problems += check(material)

    if kinds and len(kinds) != len(subtitles):
        problems.append(Problem(ERROR, "Different number of cues", None,
                                f"{len(subtitles)} subtitles here, {len(kinds)} cues in {options.cues}"))
    against = options.source or options.cues
    print(f"{options.translation}: {len(subtitles)} subtitles, {lang.name}"
          + (f", compared with {against}" if against else ", without a source to compare with"))
    print_report(problems, None if options.all else PLACES_SHOWN)
    return 1 if any(p.severity == ERROR for p in problems) else 0


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
