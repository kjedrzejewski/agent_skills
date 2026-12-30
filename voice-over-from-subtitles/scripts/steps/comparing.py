"""comparing.py -- does the voice still say what the original says? The steps "compare" and "correct".

  compare    comparison.md: original, subtitles and voice side by side, for somebody who checks the sense
  correct    puts the corrected sentences from a table into script.txt

Once the script is rewritten for speaking, nothing in it shows what was shortened. A sentence that has changed its
sense sounds as good as any other, so somebody has to see it next to the original.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from common.languages import text_length
from common.media import clock
from common.subtitles import plain_text
from common.system import fail, write_file

from .fitting import speaking_rate
from .project import Project, command, counted, relative_to
from .recording import load, takes
from .script import SENTENCE, Script, Sentence, spoken

MUCH_SHORTER = 0.5          # a voice that says less than this part of the subtitles deserves a second look
SHORT = 25                  # characters; in a shorter subtitle a few words less mean nothing
MOST_SHOWN = 4              # lines left out together; of more, such as a song, only the first and the last
QUESTION = re.compile(r"[?？؟]")
CORRECTIONS = "script.fixes.txt"

INSTRUCTIONS = """\
Write only corrections, to {file} next to this file; if there are none, say so under "# notes":

    52-53 | the whole new text of this sentence, with its [tone] || what was wrong
    # notes
    remarks about the whole, lines without a voice that would be missed

- Compare the voice with the original, not only with the subtitles: who does what to whom, conditions, negations,
  numbers, names, whether it is a question, gender and forms of address. It may say less. It may not say something
  else, and it has to keep what the next sentence answers to.
- "room": characters that can be said before the next sentence. A longer text comes too late.
- (!) marks what a program found: much shorter than the subtitles, or a question only in one of them. Most of
  these places are right.
- "not read": lines without a voice. Would somebody who does not look at the subtitles miss them?
- Style is not the subject: leave a sentence that is right as it is."""


# ---------------------------------------------------------------- the step "compare"

def _cues(project: Project) -> dict[int, dict]:
    """What cues.json says about every line; empty when it is not known."""
    if not project.cues or not project.cues.is_file():
        return {}
    return {cue["n"]: cue for cue in json.loads(project.cues.read_text(encoding="utf-8"))["cues"]}


def _who(cue: dict) -> str:
    """"Aya (f) → Ren (m) · worried"."""
    if not cue.get("speaker"):
        return "" if cue.get("kind", "dialogue") == "dialogue" else cue["kind"]
    gender = f" ({cue['gender']})" if cue.get("gender") else ""
    listener = f" → {cue['to']}" if cue.get("to") else ""
    return f"{cue['speaker']}{gender}{listener}" + (f" · {cue['tone']}" if cue.get("tone") else "")


def _one_line(text: str) -> str:
    return " ".join(plain_text(text).split())


def _remarks(subtitles: str, voice: str) -> str:
    """What a program can notice without understanding the text."""
    found, share = [], text_length(voice) / max(1, text_length(subtitles))
    if share < MUCH_SHORTER and text_length(subtitles) >= SHORT:
        found.append(f"{100 * share:.0f}% of the subtitles")
    if bool(QUESTION.search(subtitles)) != bool(QUESTION.search(voice)):
        found.append("a question only in the subtitles" if QUESTION.search(subtitles) else "a question only here")
    return f"   (!) {'; '.join(found)}" if found else ""


def _rows(script: Script, sentence: Sentence, following: Sentence | None, cues: dict[int, dict],
          rate: float) -> list[str]:
    """One sentence of the voice with everything it stands for."""
    numbers = range(sentence.first, sentence.last + 1)
    who = "; ".join(dict.fromkeys(filter(None, (_who(cues.get(number, {})) for number in numbers))))
    original = " ".join(_one_line(cues[number]["text"]) for number in numbers if number in cues)
    subtitles = " ".join(_one_line(script.subtitles[number - 1].text) for number in numbers)
    voice = " ".join(sentence.written.split())
    size = [f"{text_length(spoken(voice)):.0f} characters"]
    if following:
        size.append(f"room {max(0.0, following.cue - sentence.cue) * rate:.0f}")
    rows = [f"[{clock(sentence.cue, 1)}] #{sentence.lines}  {who}".rstrip()]
    rows += [f"  original:   {original}"] if original else []
    return [*rows, f"  subtitles:  {subtitles}",
            f"  voice:      {voice}   ({', '.join(size)}){_remarks(subtitles, spoken(voice))}"]


def _same_reason(script: Script, numbers: list[int]) -> list[int]:
    """The first lines that follow one another and are left out for one reason, such as the lines of a song."""
    size = 1
    while (size < len(numbers) and numbers[size] == numbers[0] + size
           and script.unread[numbers[size]] == script.unread[numbers[0]]):
        size += 1
    return numbers[:size]


def _left_out_row(script: Script, numbers: list[int]) -> str:
    texts = [_one_line(script.subtitles[number - 1].text) for number in numbers]
    shown = " / ".join(texts if len(texts) <= MOST_SHOWN else [texts[0], "…", texts[-1]])
    lines = f"{numbers[0]}-{numbers[-1]}" if len(numbers) > 1 else str(numbers[0])
    return (f"[{clock(script.subtitles[numbers[0] - 1].start, 1)}] #{lines}  not read: {shown}   "
            f"({script.unread[numbers[0]] or 'no reason given'})")


def compare(project: Project, script: Script, cues_file: Path | None) -> int:
    """The step "compare"."""
    if cues_file:
        if not cues_file.is_file():
            fail(f"No such file: {cues_file}", 2)
        project.settings.cues, project.cues = relative_to(project.folder, cues_file), cues_file
        project.save()
    cues, rate = _cues(project), speaking_rate(project, takes(project, script))[0]
    read = sorted((s for s in script.sentences if not s.muted), key=lambda s: s.cue)
    following = dict(zip(map(id, read), read[1:]))
    rows, waiting = [], sorted(script.unread)

    def left_out(before: float) -> list[str]:
        """Lines without a voice up to this time, in their place between the sentences."""
        found = []
        while waiting and script.subtitles[waiting[0] - 1].start <= before:
            together = _same_reason(script, waiting)
            del waiting[:len(together)]
            found.append(_left_out_row(script, together))
        return found

    for scene in script.scenes:
        rows += ["", f"== {scene.name} {scene.about}".rstrip()]
        for sentence in scene.sentences:
            if not sentence.muted:
                rows += left_out(sentence.cue)
                rows += _rows(script, sentence, following.get(id(sentence)), cues, rate)
    rows += left_out(float("inf"))
    file = project.folder / "comparison.md"
    title = f"# Does the voice still say the same? {project.language.name}, {counted(len(read), 'sentence')}"
    write_file(file, "\n".join([title, "", INSTRUCTIONS.format(file=CORRECTIONS), *rows]) + "\n")
    marked = sum("(!)" in row for row in rows)
    print(f"{file}: {counted(len(read), 'sentence')}, {marked} worth a second look, "
          f"{counted(len(script.unread), 'line')} not read")
    if not cues:
        print("Without the original, because cues.json is not known. Add it with --cues.")
    print(f"Next: somebody other than the author of the script reads it and writes {CORRECTIONS}, then:\n"
          f"  {command('correct', project.folder)} {project.folder / CORRECTIONS}")
    return 0


# ---------------------------------------------------------------- the step "correct"

def _read_corrections(file: Path) -> tuple[dict[str, str], list[str]]:
    """({"52-53": new text}, remarks). A reason after || is for people only."""
    if not file.is_file():
        fail(f"No such file: {file}", 2)
    texts, notes, wrong, in_notes = {}, [], [], False
    for row in filter(None, map(str.strip, file.read_text(encoding="utf-8-sig").splitlines())):
        if row.startswith("#") and not re.match(r"#\s*\d", row):
            in_notes = "note" in row.lower()
        elif in_notes:
            notes.append(row)
        elif match := re.match(r"#?\s*(\d+)(?:\s*[-–]\s*(\d+))?\s*\|\s*(.+)$", row):
            lines = f"{match[1]}-{match[2]}" if match[2] and match[2] != match[1] else match[1]
            text = match[3].split("||")[0].strip()
            wrong += [row] if lines in texts or not spoken(text) else []
            texts[lines] = text
        else:
            wrong.append(row)
    if wrong:
        fail("Nothing has been changed. Rows that cannot be used (expected \"12-13 | text || reason\", each "
             "sentence once):\n  " + "\n  ".join(wrong))
    return texts, notes


def correct(project: Project, script: Script, file: Path) -> int:
    """The step "correct": all rows of the table, or none if one of them fits no sentence."""
    texts, notes = _read_corrections(file)
    current = {sentence.lines: scene for scene in script.scenes for sentence in scene.sentences
               if not sentence.muted}
    if unknown := [lines for lines in texts if lines not in current]:
        fail(f"Nothing has been changed. The voice has no sentence with exactly these lines: "
             f"{', '.join(f'#{lines}' for lines in unknown)}")
    recorded = {take.name: len(take.text) for take in takes(project, script) if load(project, take)}
    rows = project.script_file.read_text(encoding="utf-8-sig").splitlines()
    for place, row in enumerate(rows):
        match = SENTENCE.match(row.strip())
        if match and not match["x"]:
            last = match["last"] if match["last"] != match["first"] else None
            text = texts.get(f"{match['first']}-{last}" if last else match["first"])
            if text:
                rows[place] = f"{row.strip()[:match.start('text')]}{text}"
    write_file(project.script_file, "\n".join(rows) + "\n")
    print(f"{project.script_file}: {counted(len(texts), 'sentence')} corrected")
    if again := {scene.name: recorded[scene.name] for lines, scene in current.items()
                 if lines in texts and scene.name in recorded}:
        print(f"Recorded already, so these scenes have to be recorded again ({sum(again.values())} characters): "
              f"{', '.join(again)}. A short scene with the new sentence alone is cheaper, see the reference on "
              f"recording.")
    for note in notes:
        print(f"note: {note}")
    print(f"Next: {command('check', project.folder)}")
    return 0
