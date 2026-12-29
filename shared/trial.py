"""trial.py -- runs the steps of a self test and reports what works (used by the self_test.py scripts)."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

from .system import fail

SCRIPTS = Path(sys.argv[0]).resolve().parent            # the self test lies next to the tools it tries


class StepFailed(Exception):
    """A step did not give the expected result; the message says what was wrong."""


def expect(condition: bool, message: str) -> None:
    """Stop the step with a readable message if something is not as it should be."""
    if not condition:
        raise StepFailed(message)


class Trial:
    """Runs steps one after another, prints a line for each, and remembers whether all went well."""

    def __init__(self, title: str, folder: str | None = None):
        """`folder`: where the files are kept; without it they lie in a temporary one, deleted at the end."""
        self.keep = folder is not None
        self.folder = Path(folder) if folder else Path(tempfile.mkdtemp(prefix="self-test-"))
        self.folder.mkdir(parents=True, exist_ok=True)
        if any(self.folder.glob("[!.]*")):
            fail(f"The folder {self.folder} is not empty. Give the test a new one.", 2)
        self.failed: list[str] = []
        self.skipped: list[str] = []
        print(f"{title}\nWork folder: {self.folder}\n", flush=True)

    def tool(self, name: str, *arguments: object, allowed: tuple[int, ...] = (0,)) -> str:
        """Run one of the tools inside the work folder and return what it printed."""
        command = [sys.executable, str(SCRIPTS / name), *map(str, arguments)]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                cwd=self.folder)
        output = (result.stdout + result.stderr).strip()
        expect(result.returncode in allowed, f"{name} ended with code {result.returncode}: {output[-600:]}")
        return output

    def step(self, name: str, action: Callable[[], str | None], missing: str | None = None) -> None:
        """Run one step. `missing` = something it needs that this computer lacks, so the step is skipped."""
        if missing:
            self.skipped.append(name)
            print(f"  – {name:<46} skipped: {missing}", flush=True)
            return
        started = time.monotonic()
        try:
            remark = action() or ""
            print(f"  ✓ {name:<46} {time.monotonic() - started:5.1f} s  {remark}", flush=True)
        except StepFailed as problem:
            self.failed.append(name)
            print(f"  ✗ {name:<46} {problem}", flush=True)

    def finish(self) -> int:
        """Print the summary, tidy up, and return the exit code."""
        if self.failed:
            print(f"\nNot working: {', '.join(self.failed)}. Files to look at: {self.folder}")
            return 1
        if not self.keep:
            shutil.rmtree(self.folder, ignore_errors=True)
        hint = " scripts/check_setup.py says how to install what the skipped steps need."
        print(f"\nEverything that can be tried here works.{hint if self.skipped else ''}")
        return 0
