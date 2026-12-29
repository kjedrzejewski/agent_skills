"""results.py -- long ffmpeg jobs with a progress line, and putting a finished file in its place.

  end_like_ctrl_c()                          a request to end the program also ends ffmpeg
  run_ffmpeg(arguments, progress, done)      stops with a readable message when ffmpeg fails
  check_target(result, sources, overwrite)   before the work: may this file be written, is there room for it?
  unfinished_name(result)                    where it is written in the meantime
  put_in_place(unfinished, result)           after the work: replace the file, unless a player has it open
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

from .media import tool
from .system import Progress, fail, open_in


# ---------------------------------------------------------------- running ffmpeg

def end_like_ctrl_c() -> None:
    """Without this, `kill` or a closed terminal would end only the script, and ffmpeg would go on writing."""
    def stop(*_: object) -> None:
        raise KeyboardInterrupt

    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):                       # Windows has fewer signals
            signal.signal(getattr(signal, name), stop)


def run_ffmpeg(arguments: list, progress: Progress | None = None, done: float = 0,
               counts: str = "frames") -> None:
    """Run ffmpeg. `progress` counts frames of the picture, or seconds with counts="seconds"; `done` of them
    were ready before this job."""
    command = [tool("ffmpeg"), "-hide_banner", "-v", "error", "-nostdin", "-y",
               "-progress", "-", "-stats_period", "1", *map(str, arguments)]
    field, unit = ("frame", 1) if counts == "frames" else ("out_time_us", 1e-6)
    with tempfile.TemporaryFile() as messages:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=messages, text=True)
        try:
            for line in process.stdout:
                match = re.match(rf"{field}=\s*(\d+)", line)
                if match and progress:
                    progress.update(done + int(match[1]) * unit)
            process.wait()
        except BaseException:                           # also Ctrl-C: leave no ffmpeg working on its own
            process.kill()
            process.wait()                              # Windows cannot delete the file before that
            raise
        if process.returncode:
            messages.seek(0)
            text = messages.read().decode("utf-8", "replace").strip()
            fail(f"ffmpeg failed ({process.returncode}): {' '.join(command)[:600]}\n{text[-1500:]}")


# ---------------------------------------------------------------- the finished file

def check_target(result: Path, sources: list[Path], overwrite: bool, size: float = 0) -> None:
    """Refuse early what would fail after hours of work. `size` = room the result needs, in bytes."""
    if not result.parent.is_dir():
        fail(f"No such folder: {result.parent}", 2)
    if shutil.disk_usage(result.parent).free < size * 1.02:
        fail(f"Not enough room for {result.name}: about {size / 1e9:.1f} GB are needed in {result.parent}")
    if not result.exists():
        return
    if any(result.samefile(source) for source in sources):
        fail(f"{result.name} is one of the source files; choose another name for the result.", 2)
    if not overwrite:
        fail(f"{result} already exists. Add --overwrite to replace it, or choose another name.")
    player = open_in(result)
    if player:
        fail(f"{result.name} is open in {player}. Close it there and run the same command again.")


def unfinished_name(result: Path) -> Path:
    """A hidden file in the same folder. Renaming it takes no time, so a result is never half written."""
    return result.with_name(f".{result.stem}.part{result.suffix}")


def put_in_place(unfinished: Path, result: Path) -> None:
    """Give the finished file its name. A file that somebody is watching is left alone; nothing is lost."""
    player = open_in(result)
    if not player:
        try:
            os.replace(unfinished, result)
            unfinished.with_name(f"._{unfinished.name}").unlink(missing_ok=True)     # left by macOS on exFAT
            return
        except PermissionError:                         # Windows refuses to replace an open file
            player = "another program"
    aside = result.with_name(f"{result.stem}.new{result.suffix}")
    os.replace(unfinished, aside)
    fail(f"{result.name} is open in {player}, so it was not replaced.\n"
         f"The finished file is {aside}; close the old one and rename it.")
