"""plan.py -- what was decided when the work was prepared: the file blocks.json."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from common.languages import Language, language
from common.system import fail, write_file
from cue_parts.cue_file import load


@dataclass
class Plan:
    """The languages, and the first and last cue of every block ("T01", "T02"…)."""
    source: Language
    targets: list[Language]
    blocks: dict[str, tuple[int, int]]

    @property
    def title(self) -> str:
        """"Japanese → German (de), English (en)"."""
        return f"{self.source.name} → " + ", ".join(f"{lang.name} ({lang.code})" for lang in self.targets)

    @property
    def last_cue(self) -> int:
        return max(last for _, last in self.blocks.values())


def save_plan(folder: Path, plan: Plan) -> None:
    targets = [lang.code for lang in plan.targets]
    content = {"source": plan.source.code, "targets": targets, "blocks": plan.blocks}
    write_file(folder / "blocks.json", json.dumps(content) + "\n")


def load_plan(folder: Path) -> Plan:
    file = folder / "blocks.json"
    if not file.is_file():
        fail(f"There is no {file}. Prepare the work first:\n"
             f"  translation.py blocks cues.json --targets … -o {folder}")
    content = json.loads(file.read_text(encoding="utf-8"))
    return Plan(language(content["source"]), [language(code) for code in content["targets"]],
                {name: (first, last) for name, (first, last) in content["blocks"].items()})


def numbered_cues(path: str) -> tuple[list[dict], Language]:
    """The cues and their language. Their numbers must be final, because every answer refers to them."""
    document = load(path)
    cues = document["cues"]
    if not cues:
        fail(f"There are no cues in {path}")
    if [cue["n"] for cue in cues] != list(range(1, len(cues) + 1)):
        fail(f"The cues are not numbered 1…{len(cues)} by time. Do it first: cues.py number {path}")
    return cues, language(document["language"])
