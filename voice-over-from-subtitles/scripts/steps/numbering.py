"""numbering.py -- the numbers in script.txt, when lines are added to the subtitles or taken out of them later.

  remember    keeps the subtitles that the numbers belong to, as script.srt
  check       stops when the subtitles have got other lines since then
  renumber    the step: the script gets the present numbers

The text of the scenes stays as it is, so all recordings remain valid. A sentence whose lines are gone stays in
its recording, but it is muted ("x").
"""
from __future__ import annotations

import bisect
import json
import re
from pathlib import Path

from common.subtitles import Subtitle, plain_text, read_subtitles, write_srt
from common.system import fail, write_file

from .listening import read_results
from .project import Project, command, counted
from .script import LINES, label, read_script

MOVED = 10.0            # [s] a line with a corrected time is looked for so far away, if its text is the same
SAME_MOMENT = 0.5       # [s] a line with a corrected text is the one that starts so near
ROW = re.compile(rf"^(?P<mark>\s*(?:x\s+)?\+?\s*|\s*-\s*){LINES}(?P<rest>[@|].*)?$")


# ---------------------------------------------------------------- old and new numbers

def new_numbers(before: list[Subtitle], after: list[Subtitle]) -> dict[int, int]:
    """Which line has become which. Lines that are gone are missing here."""
    def text(subtitle: Subtitle) -> str:
        return " ".join(plain_text(subtitle.text).split())

    starts, pairs = [subtitle.start for subtitle in after], []
    for old in before:
        near = slice(bisect.bisect_left(starts, old.start - MOVED), bisect.bisect_right(starts, old.start + MOVED))
        for new in after[near]:
            distance, is_same = abs(new.start - old.start), text(new) == text(old)
            if is_same or distance < SAME_MOMENT:
                pairs.append((distance + (0 if is_same else MOVED), old.number, new.number))
    numbers: dict[int, int] = {}
    taken = set()
    for _, old, new in sorted(pairs):                       # the best pairs first
        if old not in numbers and new not in taken:
            numbers[old] = new
            taken.add(new)
    return numbers


def remember(project: Project) -> None:
    """Keep the subtitles as they are now: the numbers in script.txt belong to them."""
    write_srt(project.numbered_file, read_subtitles(project.need(project.subtitles, "subtitles")))


def check(project: Project) -> None:
    """Stop when lines have been added or removed, because every sentence would land in a wrong place."""
    if not project.numbered_file.is_file():
        return
    before = read_subtitles(project.numbered_file)
    after = read_subtitles(project.need(project.subtitles, "subtitles"))
    if len(before) != len(after) or any(old != new for old, new in new_numbers(before, after).items()):
        fail(f"The subtitles have got other lines since the script was written ({len(before)} then, {len(after)} "
             f"now), so the numbers in\nscript.txt do not fit any more. This puts them right, and all recordings "
             f"stay valid:\n  {command('renumber', project.folder)}\n"
             f"If the numbers in script.txt are right already, delete {project.numbered_file}.")


# ---------------------------------------------------------------- the step

def _renumbered(row: str, numbers: dict[int, int]) -> str | None:
    """A row of the script with its new numbers; None for a line that was not read and is gone."""
    match = ROW.match(row)
    if not match:
        return row                                          # a scene, a remark, an empty row
    first, last = int(match["first"]), int(match["last"] or match["first"])
    present = [numbers[number] for number in range(first, last + 1) if number in numbers]
    mark, rest = match["mark"], match["rest"] or ""
    if present:
        lines = f"{min(present)}-{max(present)}" if len(present) > 1 else str(present[0])
        return f"{mark}{lines}{' ' if rest.startswith('|') else ''}{rest}"
    if "-" in mark:
        return None
    nearest = max((number for number in numbers if number < first), default=min(numbers))
    return f"x {'+' if '+' in mark else ''}{numbers[nearest]} {rest[rest.index('|'):]}"


def _spoken(rows: list[str | None]) -> list[range]:
    """The lines of every row that is read aloud."""
    found = [match for match in map(ROW.match, filter(None, rows)) if match and "-" not in match["mark"]]
    return [range(int(match["first"]), int(match["last"] or match["first"]) + 1) for match in found]


def renumber(project: Project, before: Path | None) -> int:
    """The step "renumber"."""
    old_file = before or project.numbered_file
    if not old_file.is_file():
        fail(f"No {old_file}. Give the subtitles that the script was written for with --before.", 2)
    old, new = read_subtitles(old_file), read_subtitles(project.need(project.subtitles, "subtitles"))
    numbers = new_numbers(old, new)
    if not numbers:
        fail(f"{old_file} and {project.subtitles} have no line in common.", 2)
    rows = project.script_file.read_text(encoding="utf-8-sig").splitlines()
    renumbered = [_renumbered(row, numbers) for row in rows]
    write_file(project.script_file, "\n".join(row for row in renumbered if row is not None) + "\n")
    remember(project)
    _rename_sentences(project)

    changed = sum(row != later for row, later in zip(rows, renumbered))
    print(f"{project.script_file}: {counted(changed, 'row')} changed")
    if gone := [subtitle for subtitle in old if subtitle.number not in numbers]:
        print(f"Gone from the subtitles, so a sentence about nothing else is muted now: "
              f"{', '.join(f'#{subtitle.number}' for subtitle in gone)} (old numbers)")
    added = [subtitle for subtitle in new if subtitle.number not in numbers.values()]
    if added:
        print("New in the subtitles. Read them in a scene of their own, or add rows \"- number | reason\":")
        print("\n".join(f"  {line.number} | {' '.join(plain_text(line.text).split())}" for line in added))
    if inside := [line.number for line in added if any(line.number in lines for lines in _spoken(renumbered))]:
        print(f"In the middle of a row that is spoken: {', '.join(f'#{number}' for number in inside)}. Divide "
              f"that row in two and begin the second one with \"+\";\nthe text of the scene, and so its recording, "
              f"stays the same.")
    print(f"Next: {command('check', project.folder)}")
    return 0


def _rename_sentences(project: Project) -> None:
    """What was heard in the recordings is listed with the number of every sentence."""
    results = read_results(project)
    for scene in read_script(project).scenes if results else ():
        names = {sentence.written: label(sentence) for sentence in scene.sentences}
        for item in results.get(scene.name, {}).get("differences", []):
            item["sentence"] = names.get(item["text"], item["sentence"])
    if results:
        write_file(project.listening_file, json.dumps(results, ensure_ascii=False, indent=1) + "\n")
