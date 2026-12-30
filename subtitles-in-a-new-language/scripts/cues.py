#!/usr/bin/env python3
r"""cues.py -- the canonical text of a film with everything known about each cue, kept in one file: cues.json.

Usage, in the order of work:
  cues.py create -o cues.json --base movie.ja.srt --lang ja --video movie.mkv --source asr=movie.asr.json
  cues.py attach cues.json en=movie.en.ass            what another file says at the same time
  cues.py gaps cues.json --against movie.asr.json     speech without a cue, cue without speech, other text
  cues.py fix cues.json fixes.txt                     corrections written by a person or an agent
  cues.py pitch cues.json                             pitch of the voice in every cue
  cues.py sheets cues.json -o speakers/               tables and pictures for finding out who speaks
  cues.py speakers cues.json speakers/S*.result.txt   take over the answers and show what is still missing
  cues.py number cues.json                            numbers 1…N by time; the last step before translation
  cues.py srt cues.json -o movie.ja.srt               the canonical text as subtitles
  cues.py show cues.json --start 10:00 --end 12:00    read a part; also --speaker NAME, --kind card
"cues.py STEP --help" lists the options of one step.

Output: cues.json, one cue per line:
  {"n": 12, "start": 61.5, "end": 63.2, "text": "…", "kind": "dialogue", "speaker": "Kenji", "gender": "m"}
  n                 identity of the cue; after "number" also its number in every SRT file
  start, end        seconds from the start of the film
  kind              dialogue (also a narrator and thoughts), song, and text from the picture: title,
                    card (narration, document, message), sign (place, board, screen), name (name caption)
  speaker, gender   who speaks; m, f or ? when it is not known
  to, tone          to whom and how it is said
  position          place on the screen as on a numeric keypad: 2 bottom (when missing), 8 top
  box               place of the text in the picture in %: left, top, right, bottom
  ad, device        true for an advertisement; true for a voice from a radio, telephone or loudspeaker
  f0                pitch of the voice in Hz
  sources           what other files say at that time, by name: "asr" = transcript, "base" = the text before
                    the first correction, any other name = subtitles that may help the translator.
                    The first line of cues.json names these files, so that cues added later hear them too
  style             a style of the style file for this cue alone (style.py); usually missing
  note              remarks

Text tables are the answers of people and agents. A section starts with "# name", every row is one line, its
fields are separated by " | ", "\n" is a line break inside a text, lines starting with // are ignored, and
"# notes" is free text. In fields, delete and speakers, n may be a range: 12-15.
  fixes.txt            # text      n | text               # time     n | start | end
                       # delete    n | reason             # fields   n | field=value | field=value
                       # add       start | end | kind | text
  screen.result.txt    # screen    start | end | kind | left,top,right,bottom | text
  S01.result.txt       # speakers  n | speaker | m, f or ? | to whom | tone | note        # text   n | text
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import statistics
from pathlib import Path

from common.languages import language, matches_language
from common.media import clock, parse_region, parse_time, video_info
from common.sounds import LIBRARY, is_chinese, sounds_of
from common.subtitles import plain_text, read_subtitles, read_text, write_srt
from common.system import fail, rerun_with, setup_console, write_file
from cue_parts.corrections import apply, read_rows
from cue_parts.cue_file import (KINDS, as_field, film_of, keep_first_version, load,
                                refuse_to_overwrite, save, to_subtitles, utterances)
from cue_parts.sources import Speech, kinds_of, read_speech, said_during

LATE = 0.7                  # s; cues that start this much later than the speech were probably not shifted
MANY = 20                   # numbers listed at most in one message
STAY = 0.5                  # s; a line added from the transcript stays so much longer than it is spoken...
APART = 0.1                 # s; ...if this much is left before the next one


def _numbers(cues: list[dict]) -> str:
    """"#3, #7, #12" for a message."""
    more = f" and {len(cues) - MANY} more" if len(cues) > MANY else ""
    return ", ".join(f"#{cue['n']}" for cue in cues[:MANY]) + more


def _files(names: list[str]) -> list[str]:
    """The files named on the command line. Not every console replaces "S*.result.txt" by the names itself.
    Only the asterisk is special, because brackets are common in the names of films."""
    files = []
    for name in names:
        found = sorted(glob.glob(glob.escape(name).replace("[*]", "*"))) if "*" in name else [name]
        files += found or fail(f"No such file: {name}")
    return files


# ---------------------------------------------------------------- create, attach

def _relative_to(folder: Path, film: str) -> str:
    """Path of the film for cues.json: relative when both lie in one folder tree, which may then be moved."""
    film_path, folder = Path(os.path.abspath(film)), Path(os.path.abspath(folder))
    try:
        together = Path(os.path.commonpath([film_path, folder])) != Path(film_path.anchor)
    except ValueError:                                      # different drives on Windows
        together = False
    return Path(os.path.relpath(film_path, folder)).as_posix() if together else film_path.as_posix()


def _cues_from_subtitles(path: str) -> list[dict]:
    """One cue per subtitle. Italics are noted, because they often mark a voice from outside the picture.
    ASS files may name the speakers; one name for all lines says nothing."""
    subtitles = read_subtitles(path)
    names_speakers = len({subtitle.name for subtitle in subtitles if subtitle.name}) > 1
    return [{"n": subtitle.number, "start": subtitle.start, "end": subtitle.end, "kind": kind,
             "text": plain_text(subtitle.text), "position": subtitle.position,
             "speaker": subtitle.name if names_speakers and kind == "dialogue" else "",
             "note": "italics" if re.search(r"<i>|\\i1", subtitle.text) else ""}
            for subtitle, kind in zip(subtitles, kinds_of(subtitles))]


def _fill_in(cues: list[dict], name: str, speech: list[Speech]) -> int:
    """Put into every cue what a file says at that time, instead of an earlier text of the same name."""
    found = 0
    for cue in cues:
        cue.setdefault("sources", {}).pop(name, None)
        said = said_during(cue, speech)
        if said:
            cue["sources"][name] = said
            found += 1
    return found


def _attach(document: dict, cues_file: str, source: str) -> None:
    """Take over what a file ("asr=movie.asr.srt") says, and remember where it is."""
    name, _, path = source.partition("=")
    if not re.fullmatch(r"[\w-]+", name) or not path:
        fail(f"\"{source}\": expected NAME=FILE, for example asr=movie.asr.srt")
    found = _fill_in(document["cues"], name, read_speech(path))
    document.setdefault("sources", {})[name] = _relative_to(Path(cues_file).parent, path)
    print(f"{name}: says something during {found} of {len(document['cues'])} cues")


def _hear_again(document: dict, cues_file: str, cues: list[dict]) -> None:
    """New cues and cues with new times get what the attached files say at that time."""
    for name, path in document.get("sources", {}).items() if cues else ():
        file = Path(cues_file).resolve().parent / path
        if file.is_file():                                  # it may have been tidied away since
            _fill_in(cues, name, read_speech(file))


def create(options: argparse.Namespace) -> int:
    refuse_to_overwrite(options.output, options.overwrite)
    lang = language(options.lang)
    cues = _cues_from_subtitles(options.base)
    if options.screen:
        apply(cues, read_rows(options.screen), ("screen",))
    if not cues:
        fail(f"There are no subtitles in {options.base}")
    document = {"language": lang.code, "cues": cues}
    for source in options.source:
        _attach(document, options.output, source)
    if options.video:
        film_of(options.output, document, options.video)
        document = {"video": _relative_to(Path(options.output).parent, options.video), **document}
    save(options.output, document)

    counts = {kind: sum(cue["kind"] == kind for cue in cues) for kind in KINDS}
    print(f"{options.output}: {len(cues)} cues; "
          + ", ".join(f"{count} {kind}" for kind, count in counts.items() if count))
    foreign = [cue for cue in cues if not matches_language(cue["text"], lang)]
    if len(foreign) > len(cues) / 10:
        print(f"Is this {lang.name}? {len(foreign)} cues are written in another script: {_numbers(foreign)}")
    brackets = [cue for cue in cues if re.fullmatch(r"\s*[(（\[［【].*[)）\]］】]\s*", cue["text"], re.S)]
    if brackets:
        print(f"Entirely in brackets, so probably text from the picture or a description of a sound: "
              f"{_numbers(brackets)}.\nUse \"cues.py fix\" to set their kind (# fields: n | kind=sign) "
              f"or to delete them.")
    above = [cue for cue in cues if cue["kind"] == "dialogue" and cue.get("position", 2) >= 7
             and cue not in brackets]
    if above and len(above) < len(cues) / 2:
        print(f"At the top of the picture: {_numbers(above)}. A second person or a radio is right as it is;\n"
              f"a sign or a caption needs its kind (cues.py fix, # fields: n | kind=sign).")
    return 0


def attach(options: argparse.Namespace) -> int:
    document = load(options.cues)
    for source in options.source:
        _attach(document, options.cues, source)
    save(options.cues, document)
    return 0


# ---------------------------------------------------------------- gaps, fix

def _print_list(title: str, rows: list[str], limit: int) -> None:
    print(f"\n{title}: {len(rows) or 'none'}")
    for row in rows[:limit]:
        print(f"  {row}")
    if len(rows) > limit:
        print(f"  … and {len(rows) - limit} more (--limit {len(rows)})")


def gaps(options: argparse.Namespace) -> int:
    from cue_parts.gaps import compare
    document, speech = load(options.cues), read_speech(options.against)
    cues, lang = document["cues"], language(document["language"])
    sounds = sounds_of(lang)
    found = compare(cues, speech, sounds)
    print(f"Compared with {options.against} ({len(speech)} pieces)"
          + ("" if found.same_language else "; it is in another language, so only the times are compared"))
    if found.delay is not None:
        side = "after" if found.delay >= 0 else "before"
        print(f"Cues start {abs(found.delay):.2f} s {side} the speech (median)")
        if abs(found.delay) > LATE:
            print("That is much: measure it with subtitle_files.py offset and shift the subtitles first.")

    starts = sorted([cue["start"] for cue in cues] + [item.start for item in found.missing])

    def row(item: Speech) -> str:
        """The end leaves time for reading, where silence follows."""
        following = next((start for start in starts if start > item.start), float("inf"))
        end = max(item.end, min(item.end + STAY, following - APART))
        return f"{item.start:.2f} | {end:.2f} | dialogue | {as_field(item.text)}"

    def place(cue: dict) -> str:
        return f"#{cue['n']} {clock(cue['start'], 1)} {as_field(cue['text'])}"

    use = "rows ready for \"# add\" in a fixes file" if found.same_language else "find out what is said"
    _print_list(f"Speech without a cue ({use})",
                [row(item) for item in found.missing if not item.doubt], options.limit)
    doubtful = [f"{item.doubt}: {row(item)}" for item in found.missing if item.doubt]
    if doubtful:
        _print_list("The same, but the transcript itself is doubtful there", doubtful, options.limit)
    _print_list("Cues nobody says (misread, not dialogue, or missing from the transcript)",
                [place(cue) for cue in found.silent], options.limit)
    if found.same_language:
        _print_list("Different text (the cue, then what is heard)",
                    [f"{place(cue)}\n      heard: {heard or '-'}" for cue, heard in found.different],
                    options.limit)
        if found.different and not sounds and is_chinese(lang):
            print(f"\nCharacters that sound the same count as different here. With the library {LIBRARY} they do "
                  f"not:\n  python3 -m pip install {LIBRARY}")
    return 0


def fix(options: argparse.Namespace) -> int:
    document = load(options.cues)
    times = {cue["n"]: (cue["start"], cue["end"]) for cue in document["cues"]}
    for path in _files(options.fixes):
        done = apply(document["cues"], read_rows(path), ("text", "time", "delete", "add", "fields", "screen"))
        for name, changes in done.items():
            print(f"{name}: {len(changes)}")
            for change in changes:
                print(f"  {as_field(change)}")
    _hear_again(document, options.cues, [cue for cue in document["cues"]
                                         if times.get(cue["n"]) != (cue["start"], cue["end"])])
    save(options.cues, document)
    print(f"{options.cues}: {len(document['cues'])} cues")
    return 0


# ---------------------------------------------------------------- pitch, sheets, speakers

def pitch(options: argparse.Namespace) -> int:
    rerun_with("numpy", how_to_install="Install it with: python3 -m pip install numpy")
    from cue_parts.pitch import measure
    document = load(options.cues)
    film = film_of(options.cues, document, options.video)
    if film is None:
        fail("cues.json does not name its film. Give it with --video.")
    spoken = [cue for cue in document["cues"] if cue["kind"] == "dialogue"]
    pitches = measure(film, options.track, spoken)
    for cue in spoken:
        cue["f0"] = pitches.get(cue["n"])
    save(options.cues, document)
    print(f"Pitch measured in {len(pitches)} of {len(spoken)} cues"
          + ("" if len(pitches) == len(spoken) else "; the others hold too little voice"))
    return 0


def sheets(options: argparse.Namespace) -> int:
    if options.size < 1:
        fail("--size: a block needs at least one cue")
    rerun_with("PIL", how_to_install="Install it with: python3 -m pip install numpy pillow")
    from cue_parts.sheets import write_sheets
    document = load(options.cues)
    film = film_of(options.cues, document, options.video)
    region = None
    if film and options.region:
        info = video_info(film)
        region = parse_region(options.region, info.width, info.height)
    cues = [cue for cue in document["cues"] if cue["kind"] != "song"]
    if not cues:
        fail("The cues hold no dialogue.")
    for line in write_sheets(cues, Path(options.output), options.size, film, region):
        print(line)
    print(f"Next: the answers S01.result.txt … (every .md file says how), then\n"
          f"  cues.py speakers {options.cues} {Path(options.output) / 'S*.result.txt'}")
    return 0


def speakers(options: argparse.Namespace) -> int:
    document = load(options.cues)
    for path in _files(options.results):
        table = read_rows(path)
        done = apply(document["cues"], table, ("speakers", "text"))
        print(f"{path}: {len(done.get('speakers', []))} rows about speakers, "
              f"{len(done.get('text', []))} corrected texts")
        for change in done.get("text", []):
            print(f"  text {as_field(change)}")
        for note in table.get("notes", []):
            print(f"  note {' | '.join(note)}")
    save(options.cues, document)
    _print_cast(document["cues"])
    return 0


def _print_cast(cues: list[dict]) -> None:
    """Everybody who speaks. Two genders of one person point to a mix-up of numbers or names."""
    spoken = [cue for cue in cues if cue["kind"] == "dialogue"]
    names = [cue["speaker"] for cue in spoken if cue.get("speaker")]
    print("\nSpeaker | gender | cues | usual pitch")
    for name in sorted(set(names), key=lambda name: (-names.count(name), name)):
        own = [cue for cue in spoken if cue.get("speaker") == name]
        genders = {gender: [cue for cue in own if cue.get("gender", "?") == gender] for gender in "mf?"}
        heights = [cue["f0"] for cue in own if cue.get("f0")]
        usual = f"{statistics.median(heights):.0f} Hz" if heights else "-"
        remark = ""
        if genders["m"] and genders["f"] and name != "?":
            rarer = min("mf", key=lambda gender: len(genders[gender]))
            remark = f"   <- two genders; {rarer} in {_numbers(genders[rarer])}"
        print(f"  {name} | {'/'.join(g for g in 'mf?' if genders[g])} | {len(own)} | {usual}{remark}")
    unknown = [cue for cue in spoken if cue.get("speaker") == "?"]
    missing = [cue for cue in spoken if not cue.get("speaker")]
    if unknown:
        print(f"Speaker not known: {_numbers(unknown)}")
    print(f"Still without a speaker: {_numbers(missing) or 'none'}")


# ---------------------------------------------------------------- number, srt, show

def _renumber_tables(folder: Path, new_numbers: dict[int, int]) -> int:
    """Give the rows of all tables in the translation folder the new numbers; returns the number of files.
    Rows of cues that have been deleted become comments."""
    def renumber(match: re.Match) -> str:
        old = int(match[2])
        return f"{match[1]}{new_numbers[old]}{match[3]}" if old in new_numbers else f"// deleted: {match[0]}"

    files = sorted(folder.glob("[!.]*.txt"))
    texts = [re.sub(r"^(\s*#?)(\d+)(\s*\|)", renumber, read_text(file), flags=re.M) for file in files]
    for file, text in zip(files, texts):
        write_file(file, text)
    return len(files)


def number(options: argparse.Namespace) -> int:
    document = load(options.cues)
    cues = document["cues"]
    new_numbers = {cue["n"]: place for place, cue in enumerate(cues, 1)}
    changed = sum(old != new for old, new in new_numbers.items())
    if not changed and not options.translation:
        print(f"The {len(cues)} cues are numbered by time already.")
        return 0
    beside = Path(options.cues).resolve().parent / "translation"
    if not options.translation and any(beside.glob("[!.]*.txt")):
        fail(f"The translation in {beside} uses the present numbers.\n"
             f"Add --translation {beside} to give its tables the new numbers together with the cues.")
    if options.translation:
        files = _renumber_tables(Path(options.translation), new_numbers)
        print(f"Tables of the translation renumbered: {files}. Next: translation.py blocks (keeps answers).")
    for cue in cues:
        cue["n"] = new_numbers[cue["n"]]
    save(options.cues, document)
    print(f"{len(cues)} cues numbered by time. {changed} have a new number, "
          f"so do not apply fixes files written before.")
    return 0


def srt(options: argparse.Namespace) -> int:
    refuse_to_overwrite(options.output, options.overwrite)
    cues = load(options.cues)["cues"]
    keep_first_version(options.output)
    write_srt(options.output, to_subtitles(cues))
    print(f"{options.output}: {len(cues)} subtitles")
    if [cue["n"] for cue in cues] != list(range(1, len(cues) + 1)):
        print("Their numbers differ from cues.json; \"cues.py number\" makes them the same.")
    return 0


def show(options: argparse.Namespace) -> int:
    start = parse_time(options.start) if options.start else 0.0
    end = parse_time(options.end) if options.end else float("inf")
    chosen = [cue for cue in load(options.cues)["cues"] if cue["end"] > start and cue["start"] < end
              and (not options.speaker or options.speaker.lower() == cue.get("speaker", "").lower())
              and (not options.kind or options.kind == cue["kind"])]
    for title, group in utterances(chosen):
        print(f"\n[{clock(group[0]['start'], 1)}] {title}")
        for cue in group:
            print(f"#{cue['n']} {as_field(cue['text'])}")
    print(f"\n{len(chosen)} cues")
    return 0


# ---------------------------------------------------------------- command line

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(metavar="STEP", required=True)

    def step(action, help_text: str, with_file: bool = True) -> argparse.ArgumentParser:
        added = steps.add_parser(action.__name__, help=help_text, description=help_text)
        added.set_defaults(action=action)
        if with_file:
            added.add_argument("cues", metavar="cues.json")
        return added

    p = step(create, "make cues.json from subtitles in the language of the film", with_file=False)
    p.add_argument("-o", "--output", required=True, metavar="cues.json")
    p.add_argument("--base", required=True, metavar="FILE",
                   help="subtitles with the text and the times (SRT, VTT, ASS)")
    p.add_argument("--lang", required=True, help="language of the film, e.g. ja")
    p.add_argument("--video", help="the film; needed for pitch and pictures")
    p.add_argument("--source", action="append", default=[], metavar="NAME=FILE",
                   help="what else says something at the same time: asr=transcript, en=English subtitles…")
    p.add_argument("--screen", metavar="FILE", help="chosen texts from the picture (section # screen)")
    p.add_argument("--overwrite", action="store_true", help="replace an existing cues.json")

    p = step(attach, "add what other files say at the same time")
    p.add_argument("source", nargs="+", metavar="NAME=FILE", help="e.g. asr=movie.asr.json en=movie.en.ass")

    p = step(gaps, "compare the cues with a transcript or with other subtitles")
    p.add_argument("--against", required=True, metavar="FILE",
                   help="transcript (JSON, SRT) or subtitles in any language")
    p.add_argument("--limit", type=int, default=40, help="rows shown in each list (default: 40)")

    p = step(fix, "apply corrections from text tables")
    p.add_argument("fixes", nargs="+", metavar="fixes.txt")

    p = step(pitch, "measure the pitch of the voice in every cue")
    p.add_argument("--video", help="the film, if it is not where cues.json says")
    p.add_argument("--track", default="0:a:0", help="audio track (default: 0:a:0)")

    p = step(sheets, "tables and pictures for finding out who speaks")
    p.add_argument("-o", "--output", required=True, metavar="FOLDER")
    p.add_argument("--size", type=int, default=100, help="cues in one block (default: 100)")
    p.add_argument("--region", metavar="x:y:w:h", help="part of the picture to show, e.g. without black bars")
    p.add_argument("--video", help="the film, if it is not where cues.json says")

    p = step(speakers, "take over who speaks from the answers to the sheets")
    p.add_argument("results", nargs="+", metavar="S01.result.txt")

    p = step(number, "number the cues 1…N by time")
    p.add_argument("--translation", metavar="FOLDER",
                   help="also renumber the tables of a translation already begun")

    p = step(srt, "write the canonical text as SRT")
    p.add_argument("-o", "--output", required=True, metavar="movie.ja.srt")
    p.add_argument("--overwrite", action="store_true", help="replace an existing file")

    p = step(show, "print a part of the cues")
    p.add_argument("--start", help="from this time on, e.g. 10:00")
    p.add_argument("--end", help="up to this time")
    p.add_argument("--speaker", help="only this speaker")
    p.add_argument("--kind", choices=KINDS, help="only this kind of text")

    options = parser.parse_args()
    return options.action(options)


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
