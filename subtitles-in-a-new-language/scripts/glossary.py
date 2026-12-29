#!/usr/bin/env python3
"""glossary.py -- names and terms that must be translated the same way everywhere.

Usage:
  glossary.py extract cues.json --glossary glossary.md -o excerpt.md --targets de,en
  glossary.py extract movie.ja.srt --glossary movie.md series.md -o excerpt.md      the first file wins
  glossary.py check --source movie.ja.srt --translation movie.de.srt --glossary glossary.md
  glossary.py length --glossary glossary.md --target de
"glossary.py STEP --help" lists the options of one step.

A glossary is one or more Markdown files with tables:

  ## People
  | ja | German | en | origin, notes |
  |---|---|---|---|
  | 灯台守 / 守さん | Leuchtturmwärter / Wärter | lighthouse keeper | official (novel) |

  First column: the source language. Variants are separated by " / "; an abbreviation may follow in brackets.
  Other columns: a language, named by its code or name ("de", "German", "Deutsch"). The remaining columns
  say where the equivalent comes from and what to watch out for.
  <!-- always --> in a heading: every translator needs this section; <!-- skip -->: it is not for them.

Output:
  extract   a glossary with only the entries whose term occurs in the text, plus the sections marked "always"
  check     cues where the term is in the source, but its equivalent is not in the translation of that cue or
            of its neighbours. Inflected forms are recognised. A pronoun or another good solution is no
            mistake, so every place needs a look. Exit code 1 when there is something to look at.
  length    own equivalents that are much longer than the original: a subtitle and a voice-over have only as
            much time as the original takes. Entries whose notes say "official" are left out.
"""
from __future__ import annotations

import argparse
import functools
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from common.languages import (SCRIPTS_WITHOUT_SPACES, Language, find_language, language, language_of_file,
                              main_script, script_of, syllables)
from common.subtitles import plain_text, read_subtitles, read_text
from common.system import fail, setup_console, write_file
from cue_parts.cue_file import load, refuse_to_overwrite

ALWAYS, SKIP = "always", "skip"             # marks in headings
BETWEEN_TERMS = r"\s+/\s+|(?<=[^\x00-\x7f])/(?=[^\x00-\x7f])|／|、|;\s"
OPENING, CLOSING = "(（[", ")）]"
STAND_IN = r"[\ue000-\uf8ff]"                # takes the place of brackets while a cell is divided

# When is a word of a text a form of the word looked for? (words in alphabets)
SAME_BEGINNING = 0.65       # forms of a word share this part of the longer one ("Haus", "Häuser")…
SHORTEST_BEGINNING = 3      # …and at least this many letters
LONGEST_ENDING = 5          # letters that may follow the complete word (cases, particles)
CHANGED_ENDING = (4, 3)     # where an equivalent is expected: letters shared at the beginning, others after them
INDEXED = 2                 # words of a text can be looked up by this many first letters
PREFIXING_SCRIPTS = ("Arab", "Hebr")        # articles and prepositions are written together with the word
MARKS_MATTER = ("Deva", "Beng", "Taml", "Telu", "Thai")     # their vowels are combining marks

SMALL_DIFFERENCE = 3        # "length": a difference of fewer syllables does not matter


# ---------------------------------------------------------------- languages in headings

def language_in_heading(text: str) -> Language | None:
    """The language that the heading of a column or a section stands for ("de", "EN (US)", "Deutsch"), or
    None."""
    text = text.strip(" *_`")
    first_word = re.split(r"[\s(\[/,:]", text, maxsplit=1)[0]
    rest = text[len(first_word):].strip()
    if len(first_word) <= 3 and rest and rest[0] not in "([/,:-":       # "no translation" is not Norwegian
        first_word = ""
    return find_language(text) or find_language(first_word)


# ---------------------------------------------------------------- reading a glossary

@dataclass
class Table:
    """The header of a table: which column holds which language."""
    section: str
    mark: str                                               # "always", "skip" or ""
    header: list[str]
    languages: dict[str, int] = field(default_factory=dict)         # code -> column

    @property
    def note_columns(self) -> list[int]:
        return [i for i in range(1, len(self.header)) if i not in self.languages.values()]


@dataclass
class Entry:
    """One row of a table."""
    table: Table
    cells: list[str]
    file: str

    @property
    def terms(self) -> list[str]:
        return variants(self.cells[0])

    @property
    def notes(self) -> str:
        return " | ".join(self.cells[i] for i in self.table.note_columns)

    def equivalents(self, code: str) -> list[str]:
        column = self.table.languages.get(code)
        return variants(self.cells[column]) if column is not None else []


def _set_brackets_aside(text: str) -> tuple[str, dict[str, str]]:
    """The text with one character in the place of every bracket, and what these characters stand for.
    Brackets inside brackets belong to the outer ones."""
    result, held, depth, start = "", {}, 0, 0
    for place, character in enumerate(text):
        if character in OPENING:
            start = start if depth else place + 1
            depth += 1
        elif character in CLOSING and depth:
            depth -= 1
            if not depth:
                stand_in = chr(0xE000 + len(held))
                held[stand_in] = text[start:place]
                result += stand_in
        elif not depth:
            result += character
    return result + (text[start - 1:] if depth else ""), held           # one that is never closed is just text


@functools.lru_cache(maxsize=None)
def variants(cell: str) -> list[str]:
    """Single terms of a cell: "Council of Defence (COD) / the Council" -> all three. In brackets only an
    abbreviation or, in scripts other than Latin, another spelling is a term; the rest is a remark. Brackets
    inside a word hold letters that may be missing: "colo(u)r" -> "color", "colour"."""
    found = []
    text, held = _set_brackets_aside(re.sub(r"[*`]", "", cell))
    for part in re.split(BETWEEN_TERMS, text):
        inside_a_word = rf"(?<=\w){STAND_IN}(?=\w)"
        terms = [re.sub(STAND_IN, " ", spelling) for spelling in (
            re.sub(inside_a_word, "", part), re.sub(inside_a_word, lambda match: held[match[0]], part))]
        script = main_script(terms[0])
        found += terms
        for stand_in in re.findall(STAND_IN, re.sub(inside_a_word, "", part)):
            for inside in re.split(BETWEEN_TERMS, held[stand_in]):
                is_abbreviation = re.fullmatch(r"\w{2,6}", inside) and inside.isupper()
                is_other_spelling = script not in ("", "Latn") and main_script(inside) == script
                if is_abbreviation or (is_other_spelling and len(inside.strip()) > 1):
                    found.append(inside)
    clean = [" ".join(re.sub(r"[\"“”„«»「」『』《》]", "", term).split()).strip(" ',.") for term in found]
    return list(dict.fromkeys(term for term in clean if any(map(str.isalnum, term))))


def _cells(line: str) -> list[str]:
    """Cells of a table row; "\\|" is a bar inside a cell."""
    inner = re.sub(r"^\s*\||(?<!\\)\|\s*$", "", line)
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", inner)]


def _new_table(section: str, mark: str, line: str) -> Table:
    table = Table(section, mark, _cells(line))
    for column, name in enumerate(table.header[1:], 1):
        found = language_in_heading(name)
        if found:
            table.languages.setdefault(found.code, column)
    return table


def _read_file(path: str | Path) -> list[Entry]:
    """All table rows of one file. A subsection inherits the mark of the section it belongs to."""
    if not Path(path).is_file():
        fail(f"No such file: {path}")
    lines = read_text(path).split("\n")
    entries: list[Entry] = []
    marks = {0: ""}                                         # level of the heading -> mark
    section, table = "", None
    for line, following in zip(lines, [*lines[1:], ""]):
        heading = re.match(r"(#+)\s+(.*)", line)
        if heading:
            level, own = len(heading[1]), re.search(rf"<!--\s*({ALWAYS}|{SKIP})\s*-->", line)
            marks = {upper: mark for upper, mark in marks.items() if upper < level}
            marks[level] = own[1] if own else marks[max(marks)]
            section, table = re.sub(r"\s*<!--.*?-->", "", heading[2]).strip(), None
        elif "|" in line and re.fullmatch(r"\s*\|?(\s*:?-+:?\s*\|)+(\s*:?-+:?\s*)?", following):
            table = _new_table(section, marks[max(marks)], line)
        elif table and "|" in line and not set(line) <= set("|-: "):
            cells = _cells(line)
            cells += [""] * (len(table.header) - len(cells))
            if cells[0]:
                entries.append(Entry(table, cells, Path(path).name))
        elif not line.strip():
            table = None
    return entries


def read_glossary(paths: list[str]) -> list[Entry]:
    """Entries of all files without the sections marked "skip". For the same term the first file wins."""
    result: list[Entry] = []
    earlier: set[str] = set()
    for path in paths:
        entries = [entry for entry in _read_file(path) if entry.table.mark != SKIP and entry.terms]
        if not entries:
            print(f"{path}: no terms found; expected a row of headers, a row of dashes, then the entries")
        result += [entry for entry in entries if entry.terms[0] not in earlier]
        earlier |= {entry.terms[0] for entry in entries}
    return result


# ---------------------------------------------------------------- finding terms in a text

@functools.lru_cache(maxsize=None)
def _is_spaceless(text: str) -> bool:
    return main_script(text) in SCRIPTS_WITHOUT_SPACES


@functools.lru_cache(maxsize=None)
def _split_words(text: str) -> tuple[str, ...]:
    """Words in small letters. Accents are dropped, because they change with the ending ("Haus", "Häuser"),
    but not in scripts that write vowels as marks. In scripts without spaces every character is a word."""
    result = []
    for character in unicodedata.normalize("NFD", text.lower()):
        kind, script = unicodedata.category(character)[0], script_of(character)
        if kind == "M" and script not in MARKS_MATTER:
            continue
        if script in SCRIPTS_WITHOUT_SPACES:
            result.append(f" {character} ")
        else:
            result.append(character if kind in "LMN" else " ")
    return tuple(unicodedata.normalize("NFC", "".join(result)).split())


def same_word(term: str, word: str, generous: bool = False) -> bool:
    """Whether a word of a text is the term or one of its inflected forms. `generous` also accepts short words
    whose last letter changes ("era", "ery"), and endings that change the word before them ("stopień",
    "stopnia"). That is right when an equivalent is expected at this place, but too much when a term is looked
    for ("casa" is not "caso")."""
    shared = len(os.path.commonprefix([term, word]))
    script = script_of(term[0])
    if term == word:
        return True
    shortest = 2 if script == "Hang" else SHORTEST_BEGINNING        # a Korean character is a whole syllable
    if shared == len(term) >= shortest and len(word) - shared <= LONGEST_ENDING:
        return True
    if script in PREFIXING_SCRIPTS and len(term) >= SHORTEST_BEGINNING and term in word:
        return True
    if generous and shared >= max(2, len(term) - 1) and len(word) <= len(term) + 2:
        return True
    beginning, ending = CHANGED_ENDING
    if generous and shared >= beginning and max(len(term), len(word)) - shared <= ending:
        return True
    return shared >= max(SHORTEST_BEGINNING, SAME_BEGINNING * max(len(term), len(word)))


class SearchText:
    """A text in which terms are looked up. A place that has been found can be covered, so that a short term
    is not found again inside a longer one."""

    def __init__(self, text: str):
        self.characters = re.sub(r"\s+", "", text.lower())
        self.words = list(_split_words(text))
        self.places: dict[str, list[int]] = {}
        for place, word in enumerate(self.words):
            self.places.setdefault(word[:INDEXED], []).append(place)

    def _candidates(self, word: str) -> list[int]:
        """Places of words that begin like this one; in prefixing scripts any word may contain it."""
        if script_of(word[0]) in PREFIXING_SCRIPTS:
            return list(range(len(self.words)))
        return self.places.get(word[:INDEXED], [])

    def contains(self, term: str, cover: bool = False) -> bool:
        """Whether the term occurs; `cover` hides the places found."""
        if _is_spaceless(term):
            return self._contains_characters(re.sub(r"\s+", "", term.lower()), cover)
        wanted = _split_words(term)
        places = [place for place in self._candidates(wanted[0])
                  if len(self.words) - place >= len(wanted)
                  and all(same_word(a, b) for a, b in zip(wanted, self.words[place:]))]
        for place in places if cover else []:
            self.words[place:place + len(wanted)] = [" "] * len(wanted)
        return bool(places)

    def _contains_characters(self, term: str, cover: bool) -> bool:
        """In scripts without spaces. A term of one character counts only where it stands alone, because
        inside a longer word it usually means something else."""
        if term not in self.characters:
            return False
        neighbour = "[\u3400-\u9fff]"                       # Chinese characters
        pattern = f"(?<!{neighbour}){term}(?!{neighbour})" if len(term) == 1 else re.escape(term)
        found = re.search(pattern, self.characters) is not None
        if found and cover:
            self.characters = re.sub(pattern, " ", self.characters)
        return found

    def contains_equivalent(self, equivalent: str, lang: Language) -> bool:
        """Whether the important words of an equivalent are there, in any order and form: in a sentence
        "Minister of Defence" may become "the Defence Minister". A long one may lack a single word."""
        if _is_spaceless(equivalent):
            return self.contains(equivalent)
        wanted, small = _split_words(equivalent), lang.no_line_end | lang.no_line_start
        important = [w for w in wanted if len(w) >= SHORTEST_BEGINNING and w not in small] or wanted
        present = [any(same_word(word, self.words[place], generous=True) for place in self._candidates(word))
                   for word in important]
        return sum(present) >= len(important) - (len(important) >= 4)


# ---------------------------------------------------------------- extract

def needed_entries(text: str, entries: list[Entry]) -> list[Entry]:
    """Entries whose term occurs in the text, and those every translator needs."""
    searched = SearchText(text)
    return [entry for entry in entries
            if entry.table.mark == ALWAYS or any(searched.contains(term) for term in entry.terms)]


def _shown_columns(table: Table, targets: list[Language]) -> list[int]:
    """The source, the wanted languages and the notes; everything when none of the languages is there."""
    wanted = [table.languages[lang.code] for lang in targets if lang.code in table.languages]
    return sorted([0, *wanted, *table.note_columns]) if wanted else list(range(len(table.header)))


def _row(cells: list[str]) -> str:
    return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"


def as_markdown(entries: list[Entry], targets: list[Language]) -> str:
    """The entries as a glossary; sections of the same name and with the same columns are joined."""
    groups: dict[tuple, list[str]] = {}
    for entry in entries:
        columns = _shown_columns(entry.table, targets)
        header = tuple(entry.table.header[i] for i in columns)
        groups.setdefault((entry.table.section, header), []).append(_row([entry.cells[i] for i in columns]))
    lines = ["# Glossary: names and terms of this text"]
    for (section, header), rows in groups.items():
        lines += ["", f"## {section or 'Terms'}", "", _row(list(header)), "|" + "---|" * len(header), *rows]
    return "\n".join(lines) + "\n"


def print_gaps(entries: list[Entry], targets: list[Language]) -> None:
    """Terms that somebody has to decide on before the translation starts."""
    for lang in targets:
        without = [entry.terms[0] for entry in entries if not entry.equivalents(lang.code)]
        if without:
            print(f"No {lang.name} equivalent yet: {', '.join(without)}")


def text_of(path: str) -> str:
    """All text of cues.json or of a subtitle file."""
    if Path(path).suffix.lower() == ".json":
        return "\n".join(cue["text"] for cue in load(path)["cues"])
    return "\n".join(plain_text(subtitle.text) for subtitle in read_subtitles(path))


def extract(options: argparse.Namespace) -> int:
    refuse_to_overwrite(options.output, options.overwrite)
    targets = [language(code) for code in options.targets.split(",")] if options.targets else []
    entries = read_glossary(options.glossary)
    needed = needed_entries(text_of(options.text), entries)
    write_file(options.output, as_markdown(needed, targets))
    print(f"{options.output}: {len(needed)} of {len(entries)} entries")
    print_gaps(needed, targets)
    return 0


# ---------------------------------------------------------------- check

@dataclass
class Place:
    """A cue in which a term occurs."""
    number: int
    source: str
    translation: str
    is_translated: bool


def _pairs(source: str, translation: str) -> list[tuple[int, str, str]]:
    """(number, source text, translation) of every cue."""
    originals, translated = read_subtitles(source), read_subtitles(translation)
    if len(originals) != len(translated):
        fail(f"{source} has {len(originals)} subtitles and {translation} has {len(translated)}. They have to "
             f"share numbers and times; check_subtitles.py shows where they part.")
    return [(a.number, plain_text(a.text), plain_text(b.text)) for a, b in zip(originals, translated)]


def look_up(pairs: list[tuple[int, str, str]], entries: list[Entry],
            lang: Language) -> dict[str, list[Place]]:
    """For every term that has an equivalent: the cues in which it occurs. Longer terms come first and cover
    their place, so that "Ministry" is not looked for inside "Defence Ministry"."""
    allowed: dict[str, list[str]] = {}
    for entry in entries:
        for term in entry.terms:
            allowed.setdefault(term, []).extend(entry.equivalents(lang.code))
    terms = sorted((term for term in allowed if allowed[term]), key=len, reverse=True)
    found: dict[str, list[Place]] = {}
    for i, (number, source, translation) in enumerate(pairs):
        text = SearchText(source)
        present = [term for term in terms if text.contains(term, cover=True)]
        nearby = SearchText("\n".join(pair[2] for pair in pairs[max(0, i - 1):i + 2])) if present else None
        for term in present:
            is_translated = any(nearby.contains_equivalent(equivalent, lang) for equivalent in allowed[term])
            title = f"{term} → {' / '.join(dict.fromkeys(allowed[term]))}"
            found.setdefault(title, []).append(Place(number, source, translation, is_translated))
    return found


def _entries_with(lang: Language, paths: list[str]) -> list[Entry]:
    """The glossary, provided that it has a column for the language."""
    entries = read_glossary(paths)
    if not any(lang.code in entry.table.languages for entry in entries):
        fail(f"The glossary has no column for {lang.name}. Its header has to say "
             f"\"{lang.code}\", \"{lang.name}\" or \"{lang.native}\".")
    return entries


def check(options: argparse.Namespace) -> int:
    lang = language(options.lang) if options.lang else language_of_file(options.translation)
    if lang is None:
        fail(f"In which language is {options.translation}? Say it with --lang.")
    pairs = _pairs(options.source, options.translation)
    found = look_up(pairs, _entries_with(lang, options.glossary), lang)
    missing = {title: [place for place in places if not place.is_translated]
               for title, places in found.items()}
    suspicious = sorted((title for title in found if missing[title]),       # never translated so: comes first
                        key=lambda title: (-len(missing[title]) / len(found[title]), -len(missing[title])))
    for title in suspicious:
        places = missing[title]
        print(f"\n{title}   missing in {len(places)} of {len(found[title])} cues")
        for place in places[:options.limit]:
            print(f"  #{place.number} {place.source} ‖ {place.translation}".replace("\n", " / "))
        if len(places) > options.limit:
            print(f"  … and {len(places) - options.limit} more (--limit {len(places)})")
    print(f"\n{len(found)} terms of the glossary occur, {len(suspicious)} of them need a look.")
    return 1 if suspicious else 0


# ---------------------------------------------------------------- length

def length(options: argparse.Namespace) -> int:
    lang, official = language(options.target), re.compile(options.official, re.I)
    rows = []
    for entry in _entries_with(lang, options.glossary):
        equivalents = entry.equivalents(lang.code)
        if not equivalents or official.search(entry.notes):
            continue
        before = syllables(entry.terms[0], language_in_heading(entry.table.header[0]))
        after = syllables(equivalents[0], lang)
        if after > options.ratio * before and after - before >= SMALL_DIFFERENCE:
            rows.append((after / before, f"({before} → {after} syllables)  {entry.terms[0]} → "
                                         f"{equivalents[0]}   ({entry.table.section}, {entry.file})"))
    for ratio, text in sorted(rows, reverse=True):
        print(f"{ratio:4.1f} times longer {text}")
    print(f"{len(rows)} own equivalents are more than {options.ratio} times as long as the original.")
    return 0


# ---------------------------------------------------------------- command line

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(metavar="STEP", required=True)

    def step(action, help_text: str) -> argparse.ArgumentParser:
        added = steps.add_parser(action.__name__, help=help_text, description=help_text)
        added.set_defaults(action=action)
        added.add_argument("--glossary", nargs="+", required=True, metavar="FILE",
                           help="Markdown files; for one term the first file wins")
        return added

    p = step(extract, "entries needed for one text")
    p.add_argument("text", metavar="cues.json|movie.ja.srt")
    p.add_argument("-o", "--output", required=True, metavar="excerpt.md")
    p.add_argument("--targets", help="only these languages, e.g. de,en (default: all columns)")
    p.add_argument("--overwrite", action="store_true", help="replace an existing excerpt")

    p = step(check, "terms whose equivalent is missing from a translation")
    p.add_argument("--source", required=True, metavar="movie.ja.srt")
    p.add_argument("--translation", required=True, metavar="movie.de.srt")
    p.add_argument("--lang", help="language of the translation, if the file name does not say it")
    p.add_argument("--limit", type=int, default=5, help="places shown for one term (default: 5)")

    p = step(length, "own equivalents much longer than the original")
    p.add_argument("--target", required=True, help="language of the equivalents, e.g. de")
    p.add_argument("--ratio", type=float, default=1.6, help="times longer that are too much (default: 1.6)")
    p.add_argument("--official", default="official", metavar="REGEX",
                   help="what the notes say when an equivalent must not be changed (default: official)")

    options = parser.parse_args()
    return options.action(options)


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
