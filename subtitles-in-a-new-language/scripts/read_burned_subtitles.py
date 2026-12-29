#!/usr/bin/env python3
r"""read_burned_subtitles.py -- reads subtitles that are a part of the picture and writes them as SRT.

Usage:
  read_burned_subtitles.py movie.mkv --region 5%:80%:90%:18% --lang es -o movie.es.srt
  read_burned_subtitles.py movie.mkv --region 5%:80%:90%:18% --lang es -o trial.srt --start 5:00 --end 7:00
  read_burned_subtitles.py film.mkv --region 0:0:1920:140 --region 0:940:1920:140 --lang ja -o film.ja.srt
  read_burned_subtitles.py show.mp4 --region 5%:78%:90%:20% --lang ko,en -o show.ko.srt --split-scripts
  read_burned_subtitles.py movie.mkv --lang es -o movie.es.srt --apply-fixes

Output:
  movie.es.srt           the subtitles; {\an8} marks those at the top, and other places follow the numeric
                         keypad, too: {\an1} is bottom left, {\an9} top right
  movie.es.other.srt     with --split-scripts: the lines written in another script than the first language
  movie.es.jsonl         one line per subtitle: time, place in % of the picture, what each reader saw
  movie.es.doubtful.md   places worth a look and why, with pictures in movie.es.doubtful_01.png and so on; also
                         letters that no reader recognised, which stand in the SRT only after you write them
  movie.es.fixes.txt     written by you: "number | correct text", without text = delete; numbers as in the
                         .jsonl and .doubtful.md files; --apply-fixes writes the SRT again with them

How it works: inspect_source.py finds the regions. On plain black (--mode bar) brightness shows from which
frame to which a text is visible. Over the film (--mode picture) a few frames per second are read, and the
edges of the letters, which stand still while the film moves, give the exact first and last frame. The frames
of a subtitle make one averaged picture with a blurred background. If two text readers are installed, both
read it; where they agree, the text is almost always right, and the rest goes to the doubtful list.
Interrupted work continues with the same command.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from common.languages import Language, language, matches_language
from common.media import clock, parse_region, video_info
from common.subtitles import Subtitle, read_text, write_srt
from common.system import fail, rerun_with, setup_console, write_file

rerun_with("numpy", how_to_install="python3 -m pip install numpy pillow")   # another Python may have it

from ocr import ENGINES, ReaderError, available, reader                     # noqa: E402
from picture_text.doubtful import write_doubtful                            # noqa: E402
from picture_text.found import Found, from_png                              # noqa: E402
from picture_text.lines import foreign_characters, normal, restore_spaces   # noqa: E402
from picture_text.opinions import (SINGLE_FRAMES, Choice, Opinion, ask,     # noqa: E402
                                   ask_first_reader, choose_text, language_of)
from picture_text.options import positive, stretch_of, whole_positive          # noqa: E402
from picture_text.strips import find_subtitles, make_strips                 # noqa: E402
from picture_text.unread import UsualPlaces, position_of                    # noqa: E402
from picture_text.work import Journal                                       # noqa: E402

SHORTEST = 0.12             # s; what vanishes sooner is noise in the film that looked like a letter
MOMENT = 0.3                # s; a text this short has been read once or twice only
CERTAIN = 0.5               # a single reader has to be at least this certain (0 = often wrong, 1 = certain)
LONG = 20.0                 # s; a text that stays this long may be a badge or a watermark
MANY_CUT = 5                # so many texts at the edge of a region mean that the region is too small


# ---------------------------------------------------------------- from found texts to subtitles

def judge(found: Found, opinions: list[Opinion], two_readers: bool,
          languages: list[Language]) -> dict | None:
    """The finished entry of one subtitle, or None when it is a pattern of the film. Letters that nobody can
    read give an entry without text."""
    choice = choose_text(opinions, languages)
    seen = [opinion for opinion in opinions if normal(opinion.text)]
    if not seen:
        return _entry(found, "", opinions, ["no reader recognises these letters"])
    if _is_noise(choice, seen):
        return None
    doubts = _doubts_about_text(choice, seen, two_readers, languages) + _doubts_about_place(found)
    if not two_readers and found.end - found.start < MOMENT:
        doubts.append(f"on the screen for only {found.end - found.start:.1f} s")
    text = choice.text if "\n" in choice.text else restore_spaces(choice.text, from_png(found.picture))
    agreement = choice.readers > 1 if two_readers else choice.variants == 1
    return _entry(found, text, opinions, doubts, agreement)


def _entry(found: Found, text: str, opinions: list[Opinion], doubts: list[str], agreement: bool = False) -> dict:
    return {"start": found.start, "end": found.end, "text": text, "position": position_of(found.box),
            "box": found.box, "readers": [{"reader": o.reader, "source": o.source, "text": o.text,
                                           "confidence": round(o.confidence, 2)} for o in opinions],
            "agreement": agreement, "doubts": doubts, "picture": found.picture, "cut": found.cut}


def _is_noise(choice: Choice, seen: list[Opinion]) -> bool:
    """A pattern in the film that looked like letters to an unsure reader: very short, or no longer to be seen
    in the averaged picture."""
    unsure = choice.readers < 2 and all(opinion.certainty < 0 for opinion in seen)
    return unsure and (len(normal(choice.text)) <= 2 or all(o.source == SINGLE_FRAMES for o in seen))


def _doubts_about_text(choice: Choice, seen: list[Opinion], two_readers: bool,
                       languages: list[Language]) -> list[str]:
    """Why the text may be wrong. Two readers that agree remove most doubts; one reader has to be certain."""
    doubts = []
    names = {opinion.reader for opinion in seen}
    if two_readers and len(names) < 2:
        doubts.append(f"only one reader ({names.pop()}) sees a text")
    elif two_readers and choice.readers < 2:
        doubts.append("the readers disagree")
    if not two_readers and max(opinion.certainty for opinion in seen) < CERTAIN:
        doubts.append("low confidence")
    if not two_readers and choice.variants > 1:
        doubts.append("read in different ways")
    strange = [foreign_characters(line, language_of(line, languages)) for line in choice.text.split("\n")]
    if any(strange):
        doubts.append(f"unusual in this language: {''.join(strange)}")
    return doubts


def _doubts_about_place(found: Found) -> list[str]:
    doubts = []
    if found.cut:
        doubts.append("touches the edge of the region, so a part may be missing")
    if found.end - found.start > LONG:
        doubts.append(f"on the screen for {found.end - found.start:.0f} s: a badge or a watermark?")
    return doubts


def without_patterns(entries: list[dict]) -> list[dict]:
    """Letters that nobody can read stay only where a subtitle may stand."""
    usual = UsualPlaces([(entry["box"], entry["text"]) for entry in entries if entry["text"]])
    return [entry for entry in entries if entry["text"] or usual.fit(entry["box"])]


# ---------------------------------------------------------------- files

class Files:
    """Names of all files that belong to one result."""

    def __init__(self, output: str):
        self.srt = Path(output if output.lower().endswith(".srt") else f"{output}.srt")
        name = self.srt.with_suffix("").name
        self.other = self.srt.with_name(f"{name}.other.srt")
        self.details = self.srt.with_name(f"{name}.jsonl")
        self.fixes = self.srt.with_name(f"{name}.fixes.txt")
        self.journal = self.srt.with_name(f"{name}.part.jsonl")


def write_subtitles(files: Files, entries: list[dict], split_by: Language | None) -> None:
    """The SRT, and with `split_by` a second one for the lines in another script."""
    own, other = [], []
    for entry in entries:
        for line in entry["text"].split("\n") if entry["text"] else ():
            target = own if not split_by or matches_language(line, split_by) else other
            if target and target[-1].number == entry["n"]:
                target[-1].text += f"\n{line}"
            else:
                target.append(Subtitle(entry["start"], entry["end"], line, position=entry["position"],
                                       number=entry["n"]))
    write_srt(files.srt, own)
    print(f"{len(own)} subtitles → {files.srt}")
    if split_by:
        write_srt(files.other, other)
        print(f"{len(other)} in another script → {files.other}")


def write_results(files: Files, entries: list[dict], split_by: Language | None) -> None:
    for number, entry in enumerate(entries, 1):
        entry["n"] = number
    keys = ("n", "start", "end", "text", "position", "box", "readers", "agreement", "doubts")
    rows = [json.dumps({key: entry[key] for key in keys}, ensure_ascii=False) for entry in entries]
    write_file(files.details, "".join(f"{row}\n" for row in rows))
    write_subtitles(files, entries, split_by)
    doubtful = [entry for entry in entries if entry["doubts"]]
    listing = write_doubtful(files.srt, doubtful)
    print(f"{len(doubtful)} worth a look → {listing}" if doubtful else "Nothing doubtful.")
    cut = sum(entry["cut"] for entry in entries)
    if cut >= MANY_CUT:
        print(f"{cut} texts touch the edge of a region: make it wider and read again with --overwrite.")


def apply_fixes(files: Files, split_by: Language | None) -> int:
    """Write the SRT again with the corrections of a person: `number | text`, without text = delete."""
    for file in (files.details, files.fixes):
        if not file.is_file():
            fail(f"No such file: {file}")
    entries = {entry["n"]: entry for entry in map(json.loads, read_text(files.details).splitlines())}
    fixed = set()
    for line in read_text(files.fixes).splitlines():
        if not line.strip() or line.startswith("//"):
            continue
        number, bar, text = line.partition("|")
        if not bar or not number.strip().isdigit() or int(number) not in entries:
            fail(f"{files.fixes.name}: cannot use the line \"{line}\"\n"
                 f"Expected: number | text, with a number from {files.details.name}")
        entries[int(number)]["text"] = text.strip().replace("\\n", "\n")
        fixed.add(int(number))
    write_subtitles(files, list(entries.values()), split_by)
    left = [str(number) for number, entry in entries.items() if entry["doubts"] and number not in fixed]
    print(f"{len(fixed)} corrections used." + (f" Still doubtful: {', '.join(left)}" if left else ""))
    return 0


# ---------------------------------------------------------------- command line

def choose_second(wish: str, first: str, languages: list[Language]) -> str | None:
    """Name of the reader that checks the first one, or None."""
    if wish == "none":
        return None
    others = [engine for engine in available(languages) if engine != first]
    if wish == "auto":
        return next(iter(others), None)
    if wish not in others:
        fail(f"The second reader \"{wish}\" cannot be used here; scripts/ocr.py --list shows what works.")
    return wish


def ask_second_reader(name: str, found: list[Found], opinions: list[list[Opinion]],
                      languages: list[Language], workers: int | None) -> bool:
    """Add the opinions of the second reader; False if it does not work, which must not stop everything."""
    try:
        with reader(languages, name, workers) as ocr:
            for said, opinion in zip(opinions, ask(found, ocr)):
                said.append(opinion)
        return True
    except ReaderError as problem:
        print(f"Going on without the second reader ({name}): {problem}")
        return False


def read_film(options: argparse.Namespace, files: Files, languages: list[Language]) -> int:
    """The whole way: find the subtitles, let the readers read them, write the results."""
    video = Path(options.video)
    info = video_info(video)
    start, end = stretch_of(info, options.start, options.end)
    regions = [parse_region(region, info.width, info.height) for region in options.region]
    settings = {"video": str(video.resolve()), "changed": video.stat().st_mtime, "regions": regions,
                "start": start, "end": end, "languages": options.lang, "mode": options.mode,
                "fps": options.fps, "faint": options.faint, "engine": options.engine}
    with reader(languages, options.engine, options.workers) as ocr:
        second = choose_second(options.second_engine, ocr.name, languages)
        strips = make_strips(video, regions, options.mode, start, end)
        modes = ", ".join("bar" if strip.on_black else "picture" for strip in strips)
        names = f"{ocr.name} and {second}" if second else f"{ocr.name} only"
        print(f"Mode: {modes}. Readers: {names}.", flush=True)
        journal = Journal(files.journal, settings)
        if journal.position is not None:
            print(f"Continuing from {clock(journal.position)}.", flush=True)
        found = find_subtitles(video, strips, ocr, options.fps, start, end, journal, options.faint)
        usual = UsualPlaces([(one.box, one.text) for one in found if one.text])
        found = [one for one in found if one.end - one.start >= SHORTEST
                 and (not one.unread or usual.fit(one.box))]
        found.sort(key=lambda one: (one.start, -one.box[1]))
        opinions = ask_first_reader(found, ocr)
    if second and not ask_second_reader(second, found, opinions, languages, options.workers):
        second = None
    entries = [judge(one, said, second is not None, languages) for one, said in zip(found, opinions)]
    split_by = languages[0] if options.split_scripts else None
    write_results(files, without_patterns([entry for entry in entries if entry]), split_by)
    journal.remove()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--region", action="append", default=[], metavar="X:Y:W:H",
                    help="where the subtitles are, in pixels or %%; may be given several times")
    ap.add_argument("--lang", required=True,
                    help="languages of the subtitles, separated by commas, the main one first")
    ap.add_argument("-o", "--output", required=True, metavar="FILE.srt")
    ap.add_argument("--mode", choices=("auto", "picture", "bar"), default="auto",
                    help="bar = letters on plain black, picture = over the film (default: found by looking)")
    ap.add_argument("--fps", type=positive, default=4.0,
                    help="how often per second the film is checked for a new text (default 4)")
    ap.add_argument("--faint", action="store_true",
                    help="for pale or half-transparent letters over the film: also looks at weaker edges")
    ap.add_argument("--engine", choices=("auto", *ENGINES), default="auto", help="text reader")
    ap.add_argument("--second-engine", choices=("auto", "none", *ENGINES), default="auto",
                    help="another reader that checks the first one (default: the next best installed)")
    ap.add_argument("--workers", type=whole_positive, metavar="N",
                    help="processes per reader (default: as many as memory allows)")
    ap.add_argument("--start", default="0", metavar="TIME", help="read only from here, e.g. 5:00")
    ap.add_argument("--end", metavar="TIME", help="read only up to here")
    ap.add_argument("--split-scripts", action="store_true", help="write bilingual subtitles to two files")
    ap.add_argument("--apply-fixes", action="store_true", help="write the SRT again with your corrections")
    ap.add_argument("--overwrite", action="store_true", help="replace an existing result")
    options = ap.parse_args()
    files = Files(options.output)
    languages = [language(code) for code in options.lang.split(",")]
    if options.apply_fixes:
        return apply_fixes(files, languages[0] if options.split_scripts else None)
    if not options.region:
        ap.error("--region is missing; inspect_source.py shows where the text is")
    if files.srt.exists() and not options.overwrite:
        fail(f"{files.srt} already exists (--overwrite reads the film again).")
    try:
        return read_film(options, files, languages)
    except ReaderError as problem:
        fail(f"The text reader stopped: {problem}\nThe same command continues from the last saved place.")
    except KeyboardInterrupt:
        fail("\nInterrupted. The same command continues from the last saved place.")


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
