#!/usr/bin/env python3
r"""translation.py -- translation in blocks: prepares the work, shows what is missing, joins the results.

Usage, in the order of work:
  translation.py blocks cues.json --targets de,en -o translation/ --glossary glossary.md --notes notes.md
  translation.py status translation/                             done, missing, next step
  translation.py review cues.json translation/                   all languages side by side for a reviewer
  translation.py assemble cues.json translation/ --base movie    movie.de.srt, movie.en.srt, movie.ja.checked.srt
  translation.py repeats cues.json --targets de,en               one sentence translated in different ways
"translation.py STEP --help" lists the options of one step.

Output, in the folder translation/:
  T01.md …            blocks for the translator: who speaks to whom, the cues, hints, some context
  glossary.md         the entries of the glossary that occur in the text; notes.md: a copy of your notes
  T01.result.txt      written by the translator, or one file for each language: T01.de.result.txt
  finished.result.txt    songs, advertisements and cards that come back word for word in earlier material
                      (--memory): their translation is taken over, so nobody has to write it again
  R01.md …            blocks for the reviewer
  R01.fixes.txt       written by the reviewer: only corrections
  own.fixes.txt       your own corrections; they are applied last
  blocks.json         which cues belong to which block
"assemble" writes one SRT file for each language; all have the same numbers and times. The checked source text
is called movie.ja.checked.srt, because movie.ja.srt is often the file the work began with.

Answers are text tables: a section "# de" for every language, rows "number | text", "\n" for a line break, and
"# notes" for remarks. In files of corrections a reason may follow: "number | better text || reason".

How it works: a block ends where a sentence ends, best at a pause. Every answer is a file of its own, so
interrupted work goes on with the blocks that are missing. A cue whose translation cannot be read in its time
stays on the screen up to one second longer, but only until the next text appears (--keep-times: never).
"""
from __future__ import annotations

import argparse
import bisect
import shlex
from pathlib import Path

from common.languages import Language, language, syllables, text_length, wrap
from common.media import clock
from common.subtitles import BOTTOM, TOP, Subtitle, read_text, write_srt
from common.system import fail, setup_console, write_file
from cue_parts.cue_file import PICTURE_KINDS, as_field, one_line, to_subtitles, utterances
from glossary import as_markdown, needed_entries, print_gaps, read_glossary
from translation_parts.answers import FINISHED, OWN, Answers, missing, ranges, read_answers, write_finished
from translation_parts.blocks import split_into_blocks, write_blocks
from translation_parts.memory import Memory, sentence_key
from translation_parts.plan import Plan, load_plan, numbered_cues, save_plan
from translation_parts.reading_time import ends_for_reading, latest_ends

TOO_FAST = 1.1              # the reviewer is told when a text exceeds the reading speed by this factor
PICTURE_LINES = 4           # a card or a sign has at most this many lines, if longer lines make it possible
SENTENCE_MARKS = ".,;:!?…—、。，！？；："          # at the end of a line: it belongs to a running text
LEFT = 4                    # place on the numeric keypad: left edge, half-way up


def _open(cues_file: str, folder: Path) -> tuple[Plan, list[dict], Answers]:
    """The plan, the cues and all answers, provided that they still belong together."""
    plan, (cues, _) = load_plan(folder), numbered_cues(cues_file)
    if len(cues) != plan.last_cue:
        fail(f"{cues_file} has {len(cues)} cues, but the blocks were made for {plan.last_cue}.\n"
             f"Make them again with translation.py blocks; the answers that are there are kept.")
    return plan, cues, read_answers(folder, plan)


def _codes(text: str | None, plan: Plan) -> list[str]:
    """Languages chosen with --targets, or all."""
    if not text:
        return [lang.code for lang in plan.targets]
    codes = [language(name).code for name in text.split(",")]
    unknown = [code for code in codes if code not in [lang.code for lang in plan.targets]]
    if unknown:
        fail(f"{', '.join(unknown)} is not among the languages of this translation: {plan.title}")
    return codes


# ---------------------------------------------------------------- blocks

def blocks(options: argparse.Namespace) -> int:
    folder = Path(options.output)
    if options.size < 1:
        fail("--size: a block needs at least one cue")
    if options.notes and not Path(options.notes).is_file():
        fail(f"No such file: {options.notes}")
    cues, source = numbered_cues(options.cues)
    targets = [language(code) for code in options.targets.split(",")]
    if source in targets:
        fail(f"{source.name} is the language of the film, so it cannot be a language to translate into.")
    parts = split_into_blocks(cues, options.size)
    plan = Plan(source, targets, {f"T{i:02d}": (part[0]["n"], part[-1]["n"])
                                  for i, part in enumerate(parts, 1)})

    reading = []
    if options.glossary:
        needed = needed_entries("\n".join(cue["text"] for cue in cues), read_glossary(options.glossary))
        write_file(folder / "glossary.md", as_markdown(needed, targets))
        reading.append("glossary.md")
        print(f"glossary.md: {len(needed)} entries")
        print_gaps(needed, targets)
    if options.notes:
        write_file(folder / "notes.md", read_text(options.notes))
        reading.append("notes.md")
    memory = Memory(options.memory, targets)
    finished = memory.finished(cues)
    write_finished(folder, plan, finished)
    if finished:
        print(f"{FINISHED}: {len(finished)} songs, advertisements and cards from earlier material")
    for line in write_blocks(folder, plan, cues, memory, finished, reading):
        print(line)
    if not any(cue.get("speaker") for cue in cues):
        print("The cues do not say who speaks, so the translator has to guess it; see cues.py sheets.")
    save_plan(folder, plan)
    if any(file.name != FINISHED for file in folder.glob("[!.]*.result.txt")):      # hidden files do not count
        print("The answers that are there already have been kept.")
    print(f"Next: translate each block (its .md file says how).\n"
          f"translation.py status {folder} shows what is missing.")
    return 0


# ---------------------------------------------------------------- status

def _state_of_block(name: str, plan: Plan, answers: Answers) -> tuple[str, bool, bool]:
    """(description, whether it is translated, whether it is reviewed)."""
    first, last = plan.blocks[name]
    lacking = missing(plan, name, answers.texts)
    reviews = [answer for answer in answers.fixes if answer.block == name.replace("T", "R")]
    if all(len(lacking.get(lang.code, [])) == last - first + 1 for lang in plan.targets):
        state = "not translated"
    elif lacking:
        state = "missing " + "; ".join(f"{code} {ranges(numbers)}" for code, numbers in lacking.items())
    else:
        state = "translated"
    if reviews:
        state += f", reviewed (corrections: {sum(review.count for review in reviews)})"
    return state, not lacking, bool(reviews)


def _next_step(folder: Path, to_translate: list[str], to_review: list[str], problems: bool) -> str:
    assembling = f"translation.py assemble cues.json {folder} --base movie"
    if to_translate:
        return f"translate or complete {', '.join(to_translate)} (each .md file says how)"
    if problems:
        return "correct the rows listed above"
    if to_review and not any((folder / f"{name}.md").exists() for name in to_review):
        return f"translation.py review cues.json {folder}, or without a review\n      {assembling}"
    if to_review:
        return f"review {', '.join(to_review)}, or without a review\n      {assembling}"
    return assembling


def status(options: argparse.Namespace) -> int:
    folder = Path(options.folder)
    plan = load_plan(folder)
    answers = read_answers(folder, plan)
    print(f"{plan.title}\n")
    to_translate, to_review = [], []
    for name, (first, last) in plan.blocks.items():
        state, translated, reviewed = _state_of_block(name, plan, answers)
        print(f"  {name}  cues {first}-{last}: {state}")
        to_translate += [] if translated else [name]
        to_review += [] if reviewed else [name.replace("T", "R")]
    for answer in answers.fixes:
        if answer.file == OWN:
            print(f"  {OWN}: corrections: {answer.count}")
    for title, lines in (("To correct", answers.problems), ("Notes", answers.notes)):
        if lines:
            print(f"\n{title}:\n  " + "\n  ".join(lines))
    print(f"\nNext: {_next_step(folder, to_translate, to_review, bool(answers.problems))}")
    return 0


# ---------------------------------------------------------------- review

def _review_instructions(name: str, folder: Path, plan: Plan, notes: list[str]) -> list[str]:
    """What a reviewer has to know."""
    lines = [f"Write only corrections to {name}.fixes.txt next to this file. If there are none, say so under",
             "# notes.", ""]
    for lang in plan.targets:
        lines += [f"    # {lang.code}", "    12 | the whole corrected text || what was wrong"]
    lines += ["    # notes", "    remarks about the whole", ""]
    reading = [file for file in ("glossary.md", "notes.md") if (folder / file).exists()]
    if reading:
        lines.append(f"- Read first: {', '.join(reading)}.")
    lines += ["- Check in this order: the sense compared with the original; names and terms; who speaks to",
              "  whom (gender, forms of address); punctuation where a sentence runs through several cues;",
              "  the language.",
              "- (!) marks a text that is too long for the time the cue is on the screen: shorten it.",
              "- (=) marks a text taken over from earlier material, where it was checked already.",
              "- A heading \"[time] speaker (gender) → to whom · tone\" and the cues below it are one",
              "  utterance; \\n is a line break."]
    return lines + (["- Notes of the translator:", *[f"  {note}" for note in notes]] if notes else [])


def _translation_row(cue: dict, lang: Language, text: str, seconds: float, is_finished: bool) -> str:
    """One translation of a cue, with a mark when it is an old one, or when it cannot be read in its time."""
    speed = text_length(text, lang) / seconds
    remark = "   (=)" if is_finished else ""
    if speed > TOO_FAST * lang.reading and cue["kind"] not in PICTURE_KINDS:
        remark += f"   (!) at most {int(seconds * lang.reading)} characters, now {text_length(text, lang):g}"
    return f"  {lang.code}: {as_field(text)}{remark}"


def review(options: argparse.Namespace) -> int:
    folder = Path(options.folder)
    plan, cues, answers = _open(options.cues, folder)
    ends = latest_ends(cues)
    for block, (first, last) in plan.blocks.items():
        if missing(plan, block, answers.texts):
            print(f"{block}: not complete yet, see translation.py status {folder}")
            continue
        name = block.replace("T", "R")
        notes = [note for answer in answers.results if answer.block == block for note in answer.notes]
        lines = [f"# {name}: review of {block}, cues {first}-{last}, {plan.title}", "",
                 *_review_instructions(name, folder, plan, notes)]
        for title, group in utterances(cues[first - 1:last]):
            lines += ["", f"[{clock(group[0]['start'], 1)}] {title}"]
            for cue in group:
                lines.append(f"#{cue['n']} {as_field(cue['text'])}")
                seconds = ends[cue["n"]] - cue["start"]
                lines += [_translation_row(cue, lang, answers.texts[lang.code][cue["n"]], seconds,
                                           answers.is_finished(lang.code, cue["n"])) for lang in plan.targets]
        write_file(folder / f"{name}.md", "\n".join(lines) + "\n")
        print(f"{name}.md: cues {first}-{last}")
    return 0


# ---------------------------------------------------------------- assemble

def _read_marks(text: str) -> dict[str, str]:
    """"de=[Werbung],en=[Ad]" -> what stands before every cue of an advertisement, by language."""
    marks = {}
    for part in filter(None, text.split(",")):
        name, _, mark = part.partition("=")
        marks[language(name).code] = mark.strip()
    return marks


def _as_running_text(lines: list[str]) -> list[str]:
    """Lines joined wherever a sentence goes on or a new one follows it. Headings and the items of a form or a
    list, which have no punctuation at their end, keep lines of their own."""
    rows = lines[:1]
    for line in lines[1:]:
        if rows[-1].rstrip("\"'”’»)")[-1:] in SENTENCE_MARKS or line[0].islower():
            rows[-1] = one_line(f"{rows[-1]}\n{line}")
        else:
            rows.append(line)
    return rows


def _lay_out_picture_text(lines: list[str], lang: Language) -> str:
    """A long card reads better in four longer lines than in eight short ones, so its lines may grow, up to
    twice the usual length. That is also what check_subtitles.py accepts for text from the picture. If this is
    not enough, breaks inside a running text go; a list of short lines stays as it is."""
    def broken(layout: list[str], length: int | None) -> str:
        return "\n".join(wrap(line, lang, length) for line in layout)

    def fits(text: str) -> bool:
        return text.count("\n") < PICTURE_LINES

    widest = 2 * lang.line
    result = broken(lines, widest)
    if not fits(result) and any(text_length(line, lang) > lang.line for line in lines):
        lines = _as_running_text(lines)
        result = broken(lines, widest)
    if not fits(result):
        return result
    if fits(usual := broken(lines, None)):
        return usual
    lengths = range(lang.line + 1, widest)              # the shortest lines that are long enough
    number = bisect.bisect_left(lengths, True, key=lambda length: fits(broken(lines, length)))
    return broken(lines, [*lengths, widest][number])


def _lay_out(text: str, cue: dict, lang: Language) -> str:
    """Break the lines. Breaks made by the translator stay if they mean something (two speakers, a caption)
    or if the lines fit; otherwise the text is broken anew."""
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    two_speakers = any(line[0] in "-–—" for line in lines[1:])
    if cue["kind"] in PICTURE_KINDS:
        return _lay_out_picture_text(lines, lang)
    if two_speakers:
        return "\n".join(wrap(line, lang) for line in lines)
    if all(text_length(line, lang) <= lang.line for line in lines):
        return "\n".join(lines)
    return wrap(one_line(text), lang)


def _finished_texts(cues: list[dict], texts: dict[int, str], lang: Language, mark: str) -> dict[int, str]:
    """Texts as they appear in the file: marked if they belong to an advertisement, and broken into lines."""
    result = {}
    for cue in cues:
        text = texts[cue["n"]]
        if mark and cue.get("ad") and not text.startswith(mark):
            text = f"{mark} {text}"
        result[cue["n"]] = _lay_out(text, cue, lang)
    return result


def _move_up(subtitles: list[Subtitle], cues: list[dict]) -> None:
    """For a film that shows subtitles of its own at the bottom: dialogue goes to the top, and signs that would
    stand there go to the left edge."""
    for subtitle, cue in zip(subtitles, cues):
        if cue["kind"] in PICTURE_KINDS and subtitle.position >= 7:
            subtitle.position = LEFT
        elif subtitle.position == BOTTOM:
            subtitle.position = TOP


def assemble(options: argparse.Namespace) -> int:
    folder = Path(options.folder)
    plan, cues, answers = _open(options.cues, folder)
    source, codes, marks = plan.source, _codes(options.targets, plan), _read_marks(options.ad_mark)
    lacking = {code: [cue["n"] for cue in cues if cue["n"] not in texts]
               for code, texts in answers.texts.items()}
    obstacles = [f"no translation, {code}: {ranges(lacking[code])}" for code in codes if lacking[code]]
    if obstacles or answers.problems:
        fail("Cannot be assembled yet.\n  " + "\n  ".join([*obstacles, *answers.problems])
             + f"\nDetails: translation.py status {folder}")

    # Every complete language counts, also one that is not written now: all files share their times.
    ends = ends_for_reading(cues, {code: answers.texts[code] for code in answers.texts if not lacking[code]})
    timed = cues if options.keep_times else [{**cue, "end": ends[cue["n"]]} for cue in cues]
    texts = {**answers.texts, source.code: {cue["n"]: cue["text"] for cue in cues}}
    paths = {code: Path(f"{options.base}.{code}.srt") for code in codes}
    paths[source.code] = Path(f"{options.base}.{source.code}.checked.srt")
    existing = [str(path) for path in paths.values() if path.exists()]
    if existing and not options.overwrite:
        fail(f"There already: {', '.join(existing)}. Add --overwrite to replace.")
    for code, path in paths.items():
        subtitles = to_subtitles(timed, _finished_texts(cues, texts[code], language(code), marks.get(code, "")))
        if options.dialogue_at == "top" and code != source.code:
            _move_up(subtitles, cues)
        write_srt(path, subtitles)
        print(f"{path}: {len(cues)} subtitles, {language(code).name}")
    print(f"Corrections applied: {sum(answer.count for answer in answers.fixes)}.")
    short = [cue["n"] for cue in cues if ends[cue["n"]] > cue["end"]]
    if short and options.keep_times:
        print(f"Too long to be read comfortably in their time: {ranges(short)}. Without --keep-times they stay\n"
              f"on the screen longer; or shorten them.")
    elif short:
        print(f"Stay on the screen longer so that they can be read: {ranges(short)}.")
    names = [shlex.quote(str(path)) for path in (paths[codes[0]], paths[source.code], options.cues)]
    print(f"Next: read the subtitles once from beginning to end, like a viewer. Corrections go to\n"
          f"  {folder / OWN}, then assemble again. After that:\n"
          f"  check_subtitles.py {names[0]} --lang {codes[0]} --source {names[1]} --cues {names[2]}")
    return 0


# ---------------------------------------------------------------- repeats

def _ways(group: list[dict], texts: dict[int, str], earlier: list[str]) -> list[str]:
    """Different translations of one sentence, each with the places where it stands."""
    ways: dict[str, tuple[str, list[str]]] = {}
    for cue in group:
        if cue["n"] in texts:
            text = texts[cue["n"]]
            ways.setdefault(sentence_key(text), (text, []))[1].append(f"#{cue['n']}")
    for text in earlier if ways else []:
        ways.setdefault(sentence_key(text), (text, []))[1].append("earlier material")
    return [f"{one_line(text)}   ({', '.join(places)})" for text, places in ways.values()]


def repeats(options: argparse.Namespace) -> int:
    beside = Path(options.cues).resolve().parent / "translation"
    folder = Path(options.folder) if options.folder else beside
    plan, cues, answers = _open(options.cues, folder)
    codes, memory = _codes(options.targets, plan), Memory(options.memory, plan.targets)
    groups: dict[str, list[dict]] = {}
    for cue in cues:
        if syllables(cue["text"]) >= options.shortest:
            groups.setdefault(sentence_key(cue["text"]), []).append(cue)
    found = 0
    for group in groups.values():
        earlier = memory.same(group[0]["text"])
        rows = []
        for code in codes:
            ways = _ways(group, answers.texts[code], earlier.get(code, []))
            rows += [f"  {code}: {way}" for way in ways] if len(ways) > 1 else []
        if rows:
            found += 1
            print(f"\n{one_line(group[0]['text'])}", *rows, sep="\n")
    print(f"\nSentences translated in more than one way: {found}. That is right where the situation\n"
          f"differs, but not for names, slogans, announcements and signs.")
    return 0


# ---------------------------------------------------------------- command line

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(metavar="STEP", required=True)

    def step(action, help_text: str) -> argparse.ArgumentParser:
        added = steps.add_parser(action.__name__, help=help_text, description=help_text)
        added.set_defaults(action=action)
        return added

    memory_help = "earlier material: the source and its translations, e.g. old.ja.srt:old.de.srt:old.en.srt"

    p = step(blocks, "prepare blocks for translators")
    p.add_argument("cues", metavar="cues.json")
    p.add_argument("--targets", required=True, help="languages to translate into, e.g. de,en")
    p.add_argument("-o", "--output", default="translation", metavar="FOLDER", help="default: translation")
    p.add_argument("--size", type=int, default=120, help="cues in one block (default: 120)")
    p.add_argument("--glossary", nargs="+", default=[], metavar="FILE",
                   help="Markdown files; for one term the first file wins")
    p.add_argument("--notes", metavar="FILE",
                   help="what translators need to know: people, plot, forms of address")
    p.add_argument("--memory", nargs="+", default=[], metavar="FILES", help=memory_help)

    p = step(status, "what is done, what is missing, the next step")
    p.add_argument("folder", metavar="translation/")

    p = step(review, "prepare blocks for a reviewer")
    p.add_argument("cues", metavar="cues.json")
    p.add_argument("folder", metavar="translation/")

    p = step(assemble, "write the subtitle files")
    p.add_argument("cues", metavar="cues.json")
    p.add_argument("folder", metavar="translation/")
    p.add_argument("--base", required=True, metavar="NAME", help="how the files begin: movie -> movie.de.srt")
    p.add_argument("--targets", help="only these languages (default: all)")
    p.add_argument("--ad-mark", default="", metavar="MARKS",
                   help="put before every cue of an advertisement, e.g. \"de=[Werbung],en=[Ad]\"")
    p.add_argument("--keep-times", action="store_true",
                   help="exactly the times of the cues, also when a translation needs longer to read")
    p.add_argument("--dialogue-at", choices=("bottom", "top"), default="bottom",
                   help="top: for a film that shows subtitles of its own at the bottom")
    p.add_argument("--overwrite", action="store_true", help="replace existing files")

    p = step(repeats, "sentences that are translated in different ways")
    p.add_argument("cues", metavar="cues.json")
    p.add_argument("folder", nargs="?", metavar="translation/", help="default: next to cues.json")
    p.add_argument("--targets", help="only these languages (default: all)")
    p.add_argument("--shortest", type=int, default=4, metavar="SYLLABLES",
                   help="skip shorter sentences, which may rightly differ (default: 4)")
    p.add_argument("--memory", nargs="+", default=[], metavar="FILES", help=memory_help)

    options = parser.parse_args()
    return options.action(options)


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
