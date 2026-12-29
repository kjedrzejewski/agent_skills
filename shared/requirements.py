"""requirements.py -- a report of what is installed and what is missing (used by the check_setup.py scripts).

Every component has a name, a purpose and an install command for macOS, Linux and Windows. Components of
one group replace each other, so one that works is enough: Vision or PaddleOCR, for example."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .languages import Language
from .media import ffmpeg_version, has_encoder
from .system import SYSTEM, memory_gb, python_with

OLDEST_FFMPEG = (5, 1)          # first version with -fps_mode and with cutting of packets by exact time
GUIDE = Path(__file__).with_name("when-something-is-missing.md")
VLC_PLACES = ("/Applications/VLC.app/Contents/MacOS/VLC", "~/Applications/VLC.app/Contents/MacOS/VLC",
              r"C:\Program Files\VideoLAN\VLC\vlc.exe", r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe")


@dataclass
class Component:
    """One line of the report. `state` says what was found, or is None when the component is missing."""
    name: str
    purpose: str
    state: str | None
    install: str = ""
    group: str = ""
    required: bool = False


def for_system(mac: str = "", linux: str = "", windows: str = "") -> str:
    """The install command for the system this runs on."""
    return {"Darwin": mac, "Linux": linux, "Windows": windows}.get(SYSTEM, linux)


# ---------------------------------------------------------------- looking around

def module_state(module: str, *commands: str) -> str | None:
    """Where a library is. The tools find another Python on their own (system.rerun_with)."""
    found = python_with(module, commands)
    if not found:
        return None
    return "in this Python" if found == sys.executable else "in another Python"


def vlc() -> str | None:
    """Path of VLC. The variable VLC points to a copy in an unusual place."""
    places = [os.environ.get("VLC"), shutil.which("vlc"), *(os.path.expanduser(place) for place in VLC_PLACES)]
    return next((place for place in places if place and Path(place).exists()), None)


def command_line_tools() -> bool:
    """Whether macOS can compile the small program that asks Vision for text. Without the developer tools the
    command `swiftc` exists too, but only opens a window that offers to install them."""
    return bool(shutil.which("swiftc")) and not subprocess.run(["xcode-select", "-p"], capture_output=True).returncode


def graphics_card() -> str:
    """What can speed up transcription: an NVIDIA card, an Apple chip or nothing."""
    if shutil.which("nvidia-smi"):
        query = ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"]
        result = subprocess.run(query, capture_output=True, text=True)
        if result.returncode == 0 and result.stdout.strip():
            return f"NVIDIA {result.stdout.splitlines()[0]} (cuda)"
    if SYSTEM == "Darwin" and platform.machine() == "arm64":
        return "Apple chip (mps)"
    return "none (transcription on the processor, several times slower)"


def font_for(lang: Language) -> str | None:
    """The first font from the language table that this system has."""
    if shutil.which("fc-list"):
        families = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True).stdout.lower()
        return next((font for font in lang.fonts if font.lower() in families), None)
    folders = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
               Path("/System/Library/Fonts"), Path("/Library/Fonts")]
    files = " ".join(p.name.lower() for folder in folders if folder.is_dir() for p in folder.rglob("*.tt?"))
    return next((font for font in lang.fonts
                 if font.lower() in files or font.lower().replace(" ", "") in files), None)


# ---------------------------------------------------------------- components needed by more than one skill

def ffmpeg(encoders: tuple[str, ...] = ()) -> list[Component]:
    """ffmpeg with ffprobe, and the picture encoders needed at joins."""
    present = all(shutil.which(os.environ.get(name.upper(), name)) for name in ("ffmpeg", "ffprobe"))
    version = ffmpeg_version() if present else (0, 0)
    shown, oldest = (".".join(map(str, numbers)) for numbers in (version, OLDEST_FFMPEG))
    if present and version < OLDEST_FFMPEG:
        print(f"ffmpeg {shown} is too old; version {oldest} or newer is needed.\n")
    install = for_system("brew install ffmpeg", "sudo apt install ffmpeg", "winget install Gyan.FFmpeg")
    found = [Component("ffmpeg and ffprobe", "reading and writing video, audio and subtitles",
                       f"version {shown}" if version >= OLDEST_FFMPEG else None, install, required=True)]
    for encoder in encoders if present else ():
        found.append(Component(f"encoder {encoder}", "re-encoding short joins",
                               "present" if has_encoder(encoder) else None,
                               "a complete build of ffmpeg (often labelled \"full\")"))
    return found


def python_library(package: str, module: str, purpose: str) -> Component:
    return Component(package, purpose, module_state(module), f"python3 -m pip install {package}", required=True)


def speech_to_text() -> Component:
    return Component("openai-whisper", "speech to text", module_state("whisper", "whisper"),
                     for_system("brew install openai-whisper", "pipx install openai-whisper",
                                "pipx install openai-whisper"))


def subtitle_preview() -> Component:
    return Component("VLC", "preview of styled subtitles", vlc() and "installed",
                     for_system("brew install --cask vlc", "sudo apt install vlc", "winget install VideoLAN.VLC"))


# ---------------------------------------------------------------- the report

def report(title: str, components: list[Component]) -> int:
    """Print the table; return 0 when work can start, 1 when something essential is missing."""
    total, free = memory_gb()
    print(f"{title}\n{SYSTEM} {platform.release()} ({platform.machine()}), Python {platform.python_version()}, "
          f"memory {total:.0f} GB ({free:.0f} GB free), {os.cpu_count()} cores, graphics: {graphics_card()}\n")
    working_groups = {c.group for c in components if c.group and c.state}
    for c in components:
        print(f"  {'✓' if c.state else '–'} {c.name:<22} {c.state or 'missing':<20} {c.purpose}")
    missing = [c for c in components if not c.state and c.group not in working_groups]
    if missing:
        print("\nHow to install what is missing:")
        for c in missing:
            choice = c.group and sum(other.group == c.group for other in components) > 1
            print(f"  {c.name}: {c.install}" + ("   [one of this group is enough]" if choice else ""))
        print(f"\nAnother way to do the same job: {GUIDE}")
    essential = [c.name for c in missing if c.required]
    if essential:
        print(f"\nCannot work without: {', '.join(essential)}")
        return 1
    print("\nReady" + (", but the steps that need the missing parts will not work." if missing else "."))
    return 0
