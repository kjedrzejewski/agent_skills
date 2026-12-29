"""work.py -- for work that takes minutes: decoding ahead, and a journal for continuing after a break."""
from __future__ import annotations

import json
import queue
import threading
from pathlib import Path
from typing import Iterable, Iterator


def read_ahead(items: Iterable, count: int) -> Iterator:
    """The same items, but up to `count` of them are prepared in the background while earlier ones are used.

    Decoding and reading text then run at the same time instead of waiting for each other."""
    ready: queue.Queue = queue.Queue(maxsize=max(1, count))
    stopped = threading.Event()

    def put(item: object, problem: BaseException | None = None) -> None:
        while not stopped.is_set():
            try:
                return ready.put((item, problem), timeout=0.2)
            except queue.Full:
                continue

    def prepare() -> None:
        iterator = iter(items)
        try:
            while not stopped.is_set():
                put(next(iterator))
        except BaseException as problem:            # also the end of the items, or ffmpeg that failed
            put(None, problem)
        finally:
            if hasattr(iterator, "close"):
                iterator.close()

    threading.Thread(target=prepare, daemon=True).start()
    try:
        while True:
            item, problem = ready.get()
            if isinstance(problem, StopIteration):
                return
            if problem:
                raise problem
            yield item
    finally:
        stopped.set()


class Journal:
    """Results of long work, added line by line as they appear.

    The first line holds the settings. Every other line holds finished entries, each with its "start" in
    seconds, and the position from which the work can go on. The same command finds its journal and continues;
    other settings start a new one. A line that a crash cut in the middle is dropped."""

    def __init__(self, path: Path, settings: dict):
        self.path = path
        self.entries: list[dict] = []
        self.position: float | None = None          # None = nothing has been done yet
        header = json.dumps({"settings": settings}, ensure_ascii=False)
        lines = self._complete_lines()
        if lines[:1] == [header] and len(lines) > 1:
            saved = [json.loads(line) for line in lines[1:]]
            self.position = saved[-1]["position"]
            # Entries after the position belong to a time that is going to be worked through again.
            self.entries = [entry for line in saved for entry in line["entries"]
                            if entry["start"] < self.position]
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = open(path, "w", encoding="utf-8")
        self.file.write(header + "\n")
        self.file.flush()
        if self.position is not None:
            self._write(self.entries)

    def _complete_lines(self) -> list[str]:
        if not self.path.exists():
            return []
        return self.path.read_text(encoding="utf-8", errors="replace").split("\n")[:-1]

    def _write(self, entries: list[dict]) -> None:
        line = json.dumps({"entries": entries, "position": self.position}, ensure_ascii=False)
        self.file.write(line + "\n")
        self.file.flush()

    def save(self, entries: list[dict], position: float) -> None:
        """Add finished entries and the place from which the work can go on."""
        self.entries += entries
        self.position = position
        self._write(entries)

    def remove(self) -> None:
        """The work is finished and its result is saved."""
        self.file.close()
        self.path.unlink(missing_ok=True)
        self.path.with_name(f"._{self.path.name}").unlink(missing_ok=True)      # macOS adds it on some drives
