"""blocks.py -- where a block ends, and what the translator gets to read: the files T01.md, T02.md…"""
from __future__ import annotations

import re
from pathlib import Path

from common.languages import Language
from common.media import clock
from common.system import write_file
from cue_parts.cue_file import PICTURE_KINDS, as_field, one_line, utterances

from .memory import Memory
from .plan import Plan
from .reading_time import latest_ends, readable_characters

CONTEXT_BEFORE, CONTEXT_AFTER = 6, 4        # cues shown around a block
LONG_PAUSE = 3.0                    # s; after such a pause no sentence goes on
SHORT_PAUSE = 0.7                   # s; in a text without punctuation a sentence probably goes on after less
PUNCTUATED = 0.3                    # a text has punctuation when this part of its cues ends with a full stop…
SENTENCE_END = re.compile(r"[.!?。！？…؟।~〜]+[\"'”’»)」』）\]]*$")
OWN_READINGS = ("asr", "ocr", "base")       # sources in the language of the film; no help for a translator
MOST_TRANSLATIONS = 3               # shown for one sentence of earlier material


# ---------------------------------------------------------------- where a block ends

def _sentence_goes_on(before: dict | None, after: dict | None, has_punctuation: bool) -> bool:
    """Whether a sentence probably continues from one spoken cue to the next."""
    if not before or not after or SENTENCE_END.search(before["text"]):
        return False
    pause = after["start"] - before["end"]
    if pause >= LONG_PAUSE or before.get("speaker") != after.get("speaker"):
        return False
    return has_punctuation or pause < SHORT_PAUSE


def _best_cut(cues: list[dict], ideal: float, size: int, has_punctuation: bool) -> int:
    """The place near `ideal` where a new block may begin: after a sentence, best at a long pause."""
    def cost(place: int) -> float:
        before = next((cue for cue in reversed(cues[:place]) if cue["kind"] == "dialogue"), None)
        after = next((cue for cue in cues[place:] if cue["kind"] == "dialogue"), None)
        pause = after["start"] - before["end"] if before and after else 0
        torn = 1000 if _sentence_goes_on(before, after, has_punctuation) else 0
        return torn + 10 * abs(place - ideal) / size - min(max(pause, 0), 5)

    first, last = max(1, round(ideal - size / 2)), min(len(cues) - 1, round(ideal + size / 2))
    return min(range(first, last + 1), key=cost)


def split_into_blocks(cues: list[dict], size: int) -> list[list[dict]]:
    """Blocks of about `size` cues, all of similar length; none ends in the middle of a sentence."""
    spoken = [cue for cue in cues if cue["kind"] == "dialogue"]
    has_punctuation = sum(bool(SENTENCE_END.search(cue["text"])) for cue in spoken) > PUNCTUATED * len(spoken)
    parts, rest = [], cues
    for left in range(max(1, round(len(cues) / size)), 1, -1):
        if len(rest) == 1:
            break
        cut = _best_cut(rest, len(rest) / left, size, has_punctuation)
        parts.append(rest[:cut])
        rest = rest[cut:]
    return [*parts, rest]


# ---------------------------------------------------------------- the text of a block

def _hints(cue: dict, latest_end: float, targets: list[Language], memory: Memory,
           finished: dict[str, str]) -> list[str]:
    """What helps to translate one cue. If it is translated already in all languages, only that."""
    def shown(text: str) -> str:
        return as_field(text) if cue["kind"] in PICTURE_KINDS else one_line(text)

    if all(lang.code in finished for lang in targets):
        return [f"done {code}: {shown(text)}" for code, text in finished.items()]
    limit = readable_characters(latest_end - cue["start"], targets)
    hints = [f"max {limit}"] if limit else []
    label, translations = "memory", memory.same(cue["text"])
    if not translations:
        sentence, translations = memory.similar(cue["text"])
        label = f"similar ({one_line(sentence)})"
    hints += [f"{label} {code}: {' | '.join(map(shown, texts[:MOST_TRANSLATIONS]))}"
              for code, texts in translations.items()]
    hints += [f"{name}: {shown(text)}" for name, text in cue.get("sources", {}).items()
              if name not in OWN_READINGS]
    if cue.get("note"):
        hints.append(f"note: {one_line(cue['note'])}")
    return hints


def _rows(cues: list[dict], hints: dict[int, list[str]] | None = None) -> list[str]:
    """Cues grouped into utterances with a heading; behind every cue its hints."""
    rows = []
    for title, group in utterances(cues):
        rows += ["", f"[{clock(group[0]['start'], 1)}] {title}"]
        for cue in group:
            more = hints[cue["n"]] if hints else []
            rows.append(" ‖ ".join([f"#{cue['n']} {as_field(cue['text'])}", *more]))
    return rows


def _instructions(name: str, plan: Plan, reading: list[str]) -> list[str]:
    """What a translator has to know to give an answer that can be used."""
    lines = [f"Write {name}.result.txt next to this file, with a row for every number under",
             "\"To translate\":", ""]
    for lang in plan.targets:
        lines += [f"    # {lang.code}", f"    12 | {lang.name} text of cue 12", "    13 | …"]
    lines += ["    # notes", "    doubts, terms the glossary lacks, departures from the hints", ""]
    if reading:
        lines.append(f"- Read first: {', '.join(reading)}. Names and terms only as given there.")
    languages = " / ".join(lang.code for lang in plan.targets)
    lines += [
        "- A heading \"[time] speaker (gender) → to whom · tone\" and the cues below it are one utterance.",
        "  Translate it as a whole, then divide it among its cues. The number of cues does not change.",
        "  Under the heading \"?\" the speaker is not known, so several people may be talking.",
        "- Two lines at most; text from the picture (card, sign, title, name) may have four. Lines are",
        "  broken automatically, so write \\n only where a break has a meaning, as between two speakers.",
        "  A long card: its heading in the first line, the text below it as one paragraph without \\n.",
        *[f"  {lang.name}: {lang.line} characters a line, {lang.reading:g} characters a second can be read."
          for lang in plan.targets],
        "- After ‖ come hints:",
        f"  max       characters that can be read while the cue is on the screen ({languages});",
        "            without this hint there is time for two full lines",
        "  done      this cue is translated already, word for word the same in earlier material: leave the",
        "            row out, unless you want to change something",
        "  memory    the same sentence in earlier material; keep its translation if the context allows",
        "  similar   a nearly identical sentence, given in brackets, and its translation",
        "  note      what is known about the cue",
        "  Anything else is what another file says at that time, only to check the sense.",
    ]
    return lines


def write_blocks(folder: Path, plan: Plan, cues: list[dict], memory: Memory, finished: dict[int, dict[str, str]],
                 reading: list[str]) -> list[str]:
    """Write T01.md… and return a line about each. `finished`: translations taken over from earlier material;
    `reading`: other files the translator has to read."""
    ends = latest_ends(cues)
    hints = {cue["n"]: _hints(cue, ends[cue["n"]], plan.targets, memory, finished.get(cue["n"], {}))
             for cue in cues}
    for old in folder.glob("T*.md"):
        if re.fullmatch(r"T\d+\.md", old.name):
            old.unlink()
    report = []
    for name, (first, last) in plan.blocks.items():
        block = cues[first - 1:last]
        before, after = cues[max(0, first - 1 - CONTEXT_BEFORE):first - 1], cues[last:last + CONTEXT_AFTER]
        lines = [f"# {name}: cues {first}-{last} of {len(cues)}, {plan.title}", ""]
        lines += _instructions(name, plan, reading)
        if before:
            lines += ["", "## Before the block (do not translate)", *_rows(before)]
        lines += ["", "## To translate", *_rows(block, hints)]
        if after:
            lines += ["", "## After the block (do not translate)", *_rows(after)]
        write_file(folder / f"{name}.md", "\n".join(lines) + "\n")
        done = sum(all(lang.code in finished.get(cue["n"], {}) for lang in plan.targets) for cue in block)
        report.append(f"{name}.md: cues {first}-{last}, {clock(block[0]['start'])}-{clock(block[-1]['end'])}"
                      + (f"; {done} of them translated already" if done else ""))
    return report
