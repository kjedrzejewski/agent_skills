"""answers.py -- what translators and reviewers have written: T01.result.txt, R01.fixes.txt, own.fixes.txt, and
what has been taken over from earlier material: finished.result.txt."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from common.system import write_file
from cue_parts.cue_file import as_field, numbers_in, read_table
from glossary import language_in_heading

from .plan import Plan

OWN = "own.fixes.txt"
FINISHED = "finished.result.txt"


@dataclass
class Answer:
    """One file. `problems` lists the rows that cannot be used, so that nothing is left out silently."""
    file: str
    texts: dict[str, dict[int, str]] = field(default_factory=dict)      # language -> number -> text
    notes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def block(self) -> str:
        """"T01" for T01.result.txt and T01.de.result.txt."""
        return self.file.split(".")[0]

    @property
    def count(self) -> int:
        return sum(map(len, self.texts.values()))


def _add_row(texts: dict[int, str], row: list[str], last_cue: int) -> None:
    """Take over a row "number | text || reason"."""
    try:
        [number] = numbers_in(row[0])
    except ValueError:
        raise ValueError(f"no number at the start of \"{' | '.join(map(as_field, row))[:70]}\"") from None
    text = row[1].split("||")[0].strip() if len(row) == 2 else ""
    if not 1 <= number <= last_cue:
        raise ValueError(f"there is no cue #{number}")
    if not text:
        raise ValueError(f"#{number} has no text")
    if number in texts:
        raise ValueError(f"#{number} occurs twice")
    texts[number] = text


def read_answer(path: Path, plan: Plan) -> Answer:
    """Read one file with sections by language and "# notes"."""
    answer = Answer(path.name)
    for name, rows in read_table(path, 2).items():
        if name == "notes":
            answer.notes = [" | ".join(row) for row in rows]
            continue
        lang = language_in_heading(name)
        if lang not in plan.targets:
            place = f"section \"# {name}\"" if name else "rows before the first section"
            known = ", ".join(f"# {target.code}" for target in plan.targets)
            answer.problems.append(f"{place}: expected {known} or # notes")
            continue
        for row in rows:
            try:
                _add_row(answer.texts.setdefault(lang.code, {}), row, plan.last_cue)
            except ValueError as problem:
                answer.problems.append(f"{lang.code}: {problem}")
    return answer


@dataclass
class Answers:
    """All files of the folder. `texts` is the present state: translations with all corrections applied."""
    finished: Answer
    results: list[Answer]
    fixes: list[Answer]
    texts: dict[str, dict[int, str]]            # language -> number -> text

    @property
    def problems(self) -> list[str]:
        files = (self.finished, *self.results, *self.fixes)
        return [f"{a.file}: {problem}" for a in files for problem in a.problems]

    @property
    def notes(self) -> list[str]:
        return [f"{a.file}: {note}" for a in (*self.results, *self.fixes) for note in a.notes]

    def is_finished(self, code: str, number: int) -> bool:
        """Whether this translation comes from earlier material, unchanged."""
        text = self.finished.texts.get(code, {}).get(number)
        return text is not None and text == self.texts[code].get(number)


def read_answers(folder: Path, plan: Plan) -> Answers:
    """Earlier material first, then the translations, the corrections of the reviewers, and your own: the later
    one wins. A row for a cue of another block, translated from the context by mistake, gives way to the answer
    of that block."""
    finished = read_answer(folder / FINISHED, plan) if (folder / FINISHED).is_file() else Answer(FINISHED)
    results = [read_answer(path, plan) for path in sorted(folder.glob("T*.result.txt"))]
    files = sorted(folder.glob("[!.]*.fixes.txt"), key=lambda path: (path.name == OWN, path.name))
    fixes = [read_answer(path, plan) for path in files]
    texts = {lang.code: dict(finished.texts.get(lang.code, {})) for lang in plan.targets}
    for answer in results:
        first, last = plan.blocks.get(answer.block, (1, plan.last_cue))
        for code, by_number in answer.texts.items():
            texts[code].update({number: text for number, text in by_number.items()
                                if first <= number <= last or number not in texts[code]})
    for answer in fixes:
        for code, by_number in answer.texts.items():
            texts[code].update(by_number)
    return Answers(finished, results, fixes, texts)


def write_finished(folder: Path, plan: Plan, finished: dict[int, dict[str, str]]) -> None:
    """Keep the translations that were taken over. Without any, the file of an earlier run goes away."""
    file = folder / FINISHED
    if not finished:
        file.unlink(missing_ok=True)
        return
    rows = ["// Songs, advertisements and cards that come back word for word, with their earlier translation.",
            "// Written by \"translation.py blocks\"; a row in T01.result.txt or in a file of corrections wins."]
    for lang in plan.targets:
        rows += [f"# {lang.code}", *(f"{number} | {as_field(texts[lang.code])}"
                                     for number, texts in sorted(finished.items()) if lang.code in texts)]
    write_file(file, "\n".join(rows) + "\n")


def missing(plan: Plan, name: str, texts: dict[str, dict[int, str]]) -> dict[str, list[int]]:
    """Cues of a block that have no translation yet, by language; languages that are complete are left out."""
    first, last = plan.blocks[name]
    found = {code: [number for number in range(first, last + 1) if number not in by_number]
             for code, by_number in texts.items()}
    return {code: numbers for code, numbers in found.items() if numbers}


def ranges(numbers: list[int]) -> str:
    """[3, 4, 5, 9] -> "3-5, 9"."""
    parts: list[list[int]] = []
    for number in numbers:
        if parts and number == parts[-1][1] + 1:
            parts[-1][1] = number
        else:
            parts.append([number, number])
    return ", ".join(str(first) if first == last else f"{first}-{last}" for first, last in parts)
