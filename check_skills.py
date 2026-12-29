#!/usr/bin/env python3
"""check_skills.py -- is everything about the skills in order: headers, shared code, links, commands, examples.

Usage:
  check_skills.py                       all skills next to this file
  check_skills.py --only links,commands

Checks:
  headers    SKILL.md has a valid name and description and is short enough to read at once
  shared     every skill finds the shared code and says where to get it
  links      every link and every file named in the documents exists
  help       every tool answers --help
  commands   every option used in the documents is known to the tool it is used with
  data       JSON files are valid
  evals      every example task has a prompt, a description of the result and at least one criterion

Output: one line per check and a list of problems. Exit code 0 = no problems, 1 = problems found.
"""
from __future__ import annotations

import argparse
import functools
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SKILLS = sorted(p.parent for p in ROOT.glob("*/SKILL.md"))
SHARED = ROOT / "shared"
SOURCE = "https://github.com/kjedrzejewski/agent_skills"
LONGEST_DESCRIPTION, LONGEST_GUIDE = 1024, 500          # limits for uploading, and for reading in one go


# ---------------------------------------------------------------- helpers

def documents(skill: Path) -> list[Path]:
    return [p for p in sorted(skill.rglob("*.md")) if not p.name.startswith("._") and "evals" not in p.parts]


def tools(skill: Path) -> list[Path]:
    """Programs to be started; other files in the folder are parts of them."""
    return [p for p in sorted((skill / "scripts").glob("*.py"))
            if not p.name.startswith("._") and "__main__" in p.read_text(encoding="utf-8")]


def tool_named(name: str, skill: Path) -> Path | None:
    """A tool of this skill or, if it has none by that name, of another skill."""
    candidates = [skill, *(s for s in SKILLS if s != skill)]
    return next((s / "scripts" / name for s in candidates if (s / "scripts" / name).is_file()), None)


@functools.lru_cache(maxsize=None)
def help_of(tool: Path, *words: str) -> tuple[int, str]:
    """Exit code and text of `tool words… --help`."""
    result = subprocess.run([sys.executable, str(tool), *words, "--help"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    return result.returncode, result.stdout + result.stderr


# ---------------------------------------------------------------- checks

def check_headers() -> list[str]:
    problems = []
    for skill in SKILLS:
        text = (skill / "SKILL.md").read_text(encoding="utf-8")
        header = re.match(r"---\n(.*?)\n---\n", text, re.S)
        if not header:
            problems.append(f"{skill.name}: SKILL.md has no header")
            continue
        fields = dict(line.split(": ", 1) for line in header[1].splitlines() if ": " in line)
        description = fields.get("description", "")
        if fields.get("name") != skill.name:
            problems.append(f"{skill.name}: the name in the header is \"{fields.get('name')}\"")
        if not 0 < len(description) <= LONGEST_DESCRIPTION:
            problems.append(f"{skill.name}: description has {len(description)} characters (limit {LONGEST_DESCRIPTION})")
        if "<" in description or ">" in description:
            problems.append(f"{skill.name}: angle brackets are not allowed in the description")
        if text.count("\n") > LONGEST_GUIDE:
            problems.append(f"{skill.name}: SKILL.md has {text.count(chr(10))} lines (limit {LONGEST_GUIDE})")
    return problems


def check_shared() -> list[str]:
    problems = []
    finders = {skill.name: skill / "scripts" / "common" for skill in SKILLS}
    texts = {name: (folder / "__init__.py").read_text(encoding="utf-8") for name, folder in finders.items()}
    if len(set(texts.values())) > 1:
        problems.append("scripts/common/__init__.py is not the same in every skill")
    for name, folder in finders.items():
        extra = [p.name for p in folder.iterdir() if p.suffix != "" and p.name[0] != "." and p.name != "__init__.py"]
        if extra:
            problems.append(f"{name}/scripts/common has files that belong in shared: {', '.join(sorted(extra))}")
        if SOURCE not in (ROOT / name / "SKILL.md").read_text(encoding="utf-8"):
            problems.append(f"{name}: SKILL.md does not say where the folder shared can be found")
    return problems


def anchors(document: Path) -> set[str]:
    """Headings of a document in the form that links use: "Ways to pay less" -> "ways-to-pay-less"."""
    headings = re.findall(r"^#+\s+(.+)$", document.read_text(encoding="utf-8"), re.M)
    return {re.sub(r"[^\w\- ]", "", heading.lower()).strip().replace(" ", "-") for heading in headings}


def check_links() -> list[str]:
    problems = []
    for document in [ROOT / "README.md", *sorted(SHARED.glob("[!.]*.md")), *(d for s in SKILLS for d in documents(s))]:
        text = document.read_text(encoding="utf-8")
        for target, anchor in re.findall(r"\]\(([^)#\s]*)(?:#([^)]*))?\)", text):
            goal = document.parent / target if target else document
            if "://" not in target and not goal.exists():
                problems.append(f"{document.relative_to(ROOT)}: broken link {target}")
            elif anchor and goal.suffix == ".md" and anchor not in anchors(goal):
                problems.append(f"{document.relative_to(ROOT)}: no heading #{anchor} in {goal.name}")
    for skill in SKILLS:
        for document in documents(skill):
            text = document.read_text(encoding="utf-8")
            where = document.relative_to(ROOT)
            for target in re.findall(r"`((?:references|assets|scripts)/[\w./-]+)`", text):
                if not (skill / target).exists():
                    problems.append(f"{where}: no such file {target}")
            for name in set(re.findall(r"\b(\w+\.py)\b", text)) - {"check_skills.py"}:
                if not tool_named(name, skill) and not list(skill.rglob(name)) and not (SHARED / name).exists():
                    problems.append(f"{where}: no such tool {name}")
    return problems


def check_help() -> list[str]:
    problems = []
    with ThreadPoolExecutor(6) as pool:                     # all at once; the answers are remembered
        list(pool.map(help_of, [tool for skill in SKILLS for tool in tools(skill)]))
    for skill in SKILLS:
        for tool in tools(skill):
            code, text = help_of(tool)
            if code or "Usage" not in text:
                problems.append(f"{tool.relative_to(ROOT)}: --help fails or shows no examples (exit code {code})")
    return problems


def commands_in(document: Path) -> list[tuple[str, list[str]]]:
    """(tool, words after it) for every command in the code blocks of a document."""
    found = []
    for block in re.findall(r"```\w*\n(.*?)```", document.read_text(encoding="utf-8"), re.S):
        for line in re.sub(r"\\\n\s*", " ", block).splitlines():
            match = re.match(r"\s*(?:python3 )?(?:[\w<>~./-]*/)?(\w+\.py)\s+(.*)", line)
            if match:
                command = re.split(r"\s{3,}|\s#\s", match[2])[0]        # the comment after a command
                found.append((match[1], command.split()))
    return found


def check_commands() -> list[str]:
    problems = []
    for skill in SKILLS:
        for document in documents(skill):
            for name, words in commands_in(document):
                tool = tool_named(name, skill)
                if not tool:
                    continue                                            # reported by the check of links
                step = [words[0]] if words and re.fullmatch(r"[a-z][a-z-]+", words[0]) else []
                known = help_of(tool)[1] + (help_of(tool, *step)[1] if step else "")
                for option in (w.split("=")[0] for w in words if w.startswith("--")):
                    if not re.search(rf"(?<![\w-]){re.escape(option)}(?![\w-])", known):
                        problems.append(f"{document.relative_to(ROOT)}: {name} {' '.join(step)} does not know {option}")
    return sorted(set(problems))


def check_data() -> list[str]:
    problems = []
    for path in sorted(ROOT.glob("*/**/*.json")):
        if path.name.startswith("._"):
            continue
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except ValueError as error:
            problems.append(f"{path.relative_to(ROOT)}: {error}")
    return problems


def check_evals() -> list[str]:
    problems = []
    for skill in SKILLS:
        cases = [p for p in sorted((skill / "evals").glob("*")) if p.is_dir()]
        if not cases:
            problems.append(f"{skill.name}: no example tasks in evals/")
        for case in cases:
            missing = [name for name in ("prompt.md", "case.yaml") if not (case / name).is_file()]
            if not list((case / "graders").glob("[!.]*.md")):
                missing.append("graders/*.md")
            if missing:
                problems.append(f"{case.relative_to(ROOT)}: missing {', '.join(missing)}")
    return problems


CHECKS = {"headers": check_headers, "shared": check_shared, "links": check_links, "help": check_help,
          "commands": check_commands, "data": check_data, "evals": check_evals}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", help="names of checks, separated by commas")
    chosen = (parser.parse_args().only or ",".join(CHECKS)).split(",")
    failed = False
    for name in chosen:
        if name not in CHECKS:
            parser.error(f"unknown check \"{name}\"; there are: {', '.join(CHECKS)}")
        problems = CHECKS[name]()
        failed |= bool(problems)
        print(f"{'✗' if problems else '✓'} {name}" + "".join(f"\n    {p}" for p in problems), flush=True)
    return int(failed)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
