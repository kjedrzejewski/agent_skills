"""system.py -- files, console, progress, memory and choice of Python.

  setup_console, fail             readable output in any script; errors as plain messages
  command_line                    a command the user can copy
  write_file, open_in             files written completely or not at all; is a file open in a player?
  Progress                        one status line every few seconds
  memory_gb, safe_workers         how many heavy processes fit in memory
  python_with, rerun_with         find the Python that has a heavy library and continue there
  helpful_library                 a small library that is useful but not required, from any Python that has it
"""
from __future__ import annotations

import ctypes
import importlib
import importlib.util
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType
from typing import NoReturn

SYSTEM = platform.system()          # "Darwin", "Linux" or "Windows"


# ---------------------------------------------------------------- console

def setup_console() -> None:
    """Make every script print correctly, also in the Windows console, and end quietly after Ctrl-C."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    def show(kind: type, error: BaseException, trace: object) -> None:
        if issubclass(kind, KeyboardInterrupt):
            print("\nInterrupted.", file=sys.stderr)
        else:
            sys.__excepthook__(kind, error, trace)

    sys.excepthook = show


def fail(message: str, code: int = 1) -> NoReturn:
    """Stop with a message a person can act on, not with a traceback."""
    print(message, file=sys.stderr, flush=True)
    raise SystemExit(code)


def command_line(script: str | Path, *arguments: object) -> str:
    """A command the user can copy: the script with its path as seen from here, and names with spaces quoted
    the way this system expects it."""
    script, here = Path(script).resolve(), Path.cwd()
    place = script.relative_to(here) if here in script.parents else script
    words = ["python" if SYSTEM == "Windows" else "python3", str(place), *map(str, arguments)]
    return subprocess.list2cmdline(words) if SYSTEM == "Windows" else shlex.join(words)


# ---------------------------------------------------------------- files

def write_file(path: str | Path, content: str | bytes, bom: bool = False) -> Path:
    """Write through a temporary file: the result is complete or absent, so an existing file means "done"."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    if isinstance(content, str):
        content = content.encode("utf-8-sig" if bom else "utf-8")
    temporary.write_bytes(content)
    os.replace(temporary, path)
    path.with_name(f"._{temporary.name}").unlink(missing_ok=True)
    return path


def remove_appledouble(folder: str | Path) -> None:
    """Delete the "._*" companions macOS adds on exFAT and network drives (each takes a whole disk block)."""
    for file in Path(folder).glob("._*"):
        file.unlink(missing_ok=True)


def open_in(path: str | Path) -> str | None:
    """Name of the program that has the file open (a player, for example), or None. Needs `lsof`."""
    if not Path(path).exists() or not shutil.which("lsof"):
        return None
    listing = subprocess.run(["lsof", "-F", "c", str(path)], capture_output=True, text=True).stdout
    names = [line[1:] for line in listing.splitlines() if line.startswith("c")]
    return names[0] if names else None


def cache_dir(name: str) -> Path:
    """The system's folder for data that can be recreated, such as a compiled helper."""
    if SYSTEM == "Darwin":
        base = Path.home() / "Library" / "Caches"
    elif SYSTEM == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    folder = base / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


# ---------------------------------------------------------------- progress

def _short_clock(seconds: float) -> str:
    minutes, rest = divmod(int(round(max(0.0, seconds))), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{rest:02d}" if hours else f"{minutes}:{rest:02d}"


class Progress:
    """A status line every few seconds: "label: 42.1% | elapsed 1:12 | left ~1:39"."""

    def __init__(self, label: str, total: float, every: float = 10.0):
        self.label, self.total, self.every = label, max(total, 1e-9), every
        self.started = self.last_line = time.monotonic()
        self.first_value: float | None = None

    def update(self, done: float) -> None:
        if self.first_value is None:                # resumed work: measure the pace from here
            self.first_value = done
        now = time.monotonic()
        if now - self.last_line < self.every:
            return
        self.last_line = now
        elapsed, gained = now - self.started, done - self.first_value
        left = f"~{_short_clock(elapsed * (self.total - done) / gained)}" if gained > 0 else "?"
        print(f"  {self.label}: {100 * done / self.total:.1f}% | elapsed {_short_clock(elapsed)} | left {left}",
              flush=True)


# ---------------------------------------------------------------- memory

def _windows_memory() -> tuple[float, float]:
    class Status(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong),
                    *[(f"value{i}", ctypes.c_ulonglong) for i in range(7)]]
    status = Status()
    status.size = ctypes.sizeof(Status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.value0 / 2**30, status.value1 / 2**30


def _mac_memory() -> tuple[float, float]:
    total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout)
    listing = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
    page = int(re.search(r"page size of (\d+)", listing)[1])
    free = sum(int(n) for n in re.findall(r"Pages (?:free|inactive|speculative|purgeable):\s+(\d+)", listing))
    return total / 2**30, free * page / 2**30


def _linux_memory() -> tuple[float, float]:
    fields = dict(re.findall(r"^(\w+):\s+(\d+) kB", Path("/proc/meminfo").read_text(), re.M))
    total, free = int(fields["MemTotal"]) / 2**20, int(fields.get("MemAvailable", fields["MemFree"])) / 2**20
    limit, used = Path("/sys/fs/cgroup/memory.max"), Path("/sys/fs/cgroup/memory.current")
    if limit.exists() and limit.read_text().strip() != "max":           # inside a container its own limit counts
        total = min(total, int(limit.read_text()) / 2**30)
        free = min(free, total - int(used.read_text()) / 2**30)
    return total, free


def memory_gb() -> tuple[float, float]:
    """(total, free) memory in GB. If the system does not tell, a small computer is assumed."""
    try:
        return {"Windows": _windows_memory, "Darwin": _mac_memory}.get(SYSTEM, _linux_memory)()
    except (OSError, ValueError, TypeError, KeyError):
        return 8.0, 4.0


def safe_workers(gb_per_worker: float, limit: int | None = None) -> int:
    """How many heavy processes to run at once: at most 60% of free memory and one per core.

    Running out of memory can freeze the whole computer, and work slows down long before that,
    once the system starts moving memory to disk. Hence the margin."""
    _, free = memory_gb()
    return max(1, min(int(0.6 * free / gb_per_worker), os.cpu_count() or 1, limit or 10**6))


# ---------------------------------------------------------------- Python with a heavy library

def _python_of_command(command: str) -> str | None:
    """Interpreter from the first line of an installed command, e.g. `whisper` in its own environment."""
    path = shutil.which(command)
    if not path:
        return None
    with open(path, "rb") as file:
        first_line = file.readline().decode("utf-8", "replace").strip()
    if not first_line.startswith("#!"):
        return None
    parts = first_line[2:].split()
    candidate = shutil.which(parts[1]) if parts[0].endswith("/env") and len(parts) > 1 else parts[0]
    return candidate if candidate and "python" in Path(candidate).name else None


def python_with(module: str, commands: tuple[str, ...] = ()) -> str | None:
    """An interpreter that has `module`, or None. Looks in: this one, the variable PYTHON_<MODULE>,
    .venv and venv in the current folder and above it, the environments of the given commands."""
    if importlib.util.find_spec(module):
        return sys.executable
    chosen = os.environ.get(f"PYTHON_{module.upper()}")
    if chosen and not shutil.which(chosen):
        fail(f"PYTHON_{module.upper()} points to {chosen}, which is not a program", 2)
    candidates = [chosen]
    for folder in (Path.cwd(), *Path.cwd().parents):
        for name in (".venv", "venv"):
            for relative in ("bin/python", "Scripts/python.exe"):
                if (folder / name / relative).exists():
                    candidates.append(str(folder / name / relative))
    candidates += [_python_of_command(command) for command in commands]
    check = f"import importlib.util as u, sys; sys.exit(not u.find_spec('{module}'))"
    for candidate in dict.fromkeys(c for c in candidates if c):
        if subprocess.run([candidate, "-c", check], capture_output=True).returncode == 0:
            return candidate
    return None


def rerun_with(module: str, commands: tuple[str, ...] = (), how_to_install: str = "") -> None:
    """If this Python lacks `module`, run the same script again in one that has it, and stop here."""
    if importlib.util.find_spec(module):
        return
    found = None if os.environ.get("RERUN_FOR_MODULE") == module else python_with(module, commands)
    if not found:
        fail(f"The library \"{module}\" is missing. {how_to_install}\n"
             f"If another Python has it, point to it with PYTHON_{module.upper()}.")
    environment = dict(os.environ, RERUN_FOR_MODULE=module)
    result = subprocess.run([found, os.path.abspath(sys.argv[0]), *sys.argv[1:]], env=environment)
    raise SystemExit(result.returncode)


def helpful_library(module: str) -> ModuleType | None:
    """A library that is not required, or None if no Python has it. If another one does, it is loaded from
    there; this works for libraries that consist of Python code alone."""
    if importlib.util.find_spec(module):
        return importlib.import_module(module)
    other = python_with(module)
    if not other:
        return None
    question = [other, "-c", f"import {module}; print({module}.__file__)"]
    file = Path(subprocess.run(question, capture_output=True, text=True).stdout.strip() or "nowhere")
    if not file.is_file():
        return None
    description = importlib.util.spec_from_file_location(
        module, file, submodule_search_locations=[str(file.parent)])
    library = sys.modules[module] = importlib.util.module_from_spec(description)
    try:
        description.loader.exec_module(library)
    except ImportError:                                         # it needs something that is only there
        del sys.modules[module]
        return None
    return library
