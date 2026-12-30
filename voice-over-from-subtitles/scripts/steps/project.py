"""project.py -- the voice-over folder: its settings (voice_over.json) and its files.

  Settings, Timing, Mixing    every adjustable value with its explanation
  Project                     the settings and the paths of all files
  open_project                an existing folder
  original_track              the soundtrack of the film that the voice is laid over
  counted, command            wording of messages: "3 scenes", "voice_over.py fit movie.voice"

Files in the folder:
  voice_over.json   settings                       script.txt       what the voice says, written by a person
  recordings/       sound and times of the words   listening.json   what speech recognition heard
                                                   script.srt       the subtitles its line numbers belong to
  plan.json         place of every sentence        words.json       time of every word in the film
  voice.flac        the voice alone                mix.m4a          the voice over the quieter original
"""
from __future__ import annotations

import glob
import json
import os
import shlex
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path

from common.languages import language
from common.media import streams
from common.system import fail, write_file

SETTINGS_FILE = "voice_over.json"


# ---------------------------------------------------------------- settings

def setting(default, about: str):
    """A value with its explanation. The explanations are also written into voice_over.json, under "about"."""
    if callable(default):
        return field(default_factory=default, metadata={"about": about})
    return field(default=default, metadata={"about": about})


@dataclass
class Timing:
    """How sentences are placed against the original. Seconds, except `tempo`."""
    lag: float = setting(0.35, "the voice starts this many seconds after the original speaker, who is heard first")
    gap: float = setting(0.15, "shortest silence between two sentences, in seconds like all the others")
    late: float = setting(0.8, "a delay up to this sounds natural; a larger one is made up for, see below")
    early: float = setting(1.0, "a sentence may start this long before the original speaker at most...")
    apart: float = setting(0.7, "...and only if this much silence stays after the previous utterance")
    pause_min: float = setting(0.09, "pauses inside sentences may be shortened to this")
    tempo: float = setting(1.15, "fastest speech (1.15 = 15% faster); what is still too long needs new text")
    pause: float = setting(0.14, "silence inside a sentence counts as a pause from this length on")
    stretch_stop: float = setting(2.5, "longest pause after . ? ! ... when the person on screen falls silent")
    stretch_dash: float = setting(1.5, "the same after a dash")
    stretch_comma: float = setting(0.9, "the same after a comma, semicolon or colon")


@dataclass
class Mixing:
    """How the voice is laid over the original."""
    duck: float = setting(-12.0, "level of the original under the voice, in dB")
    level: float = setting(0.0, "loudness of the voice against the original at its normal level, in LU")
    fade_down: float = setting(0.3, "the original gets quieter in this time before the voice, in seconds...")
    fade_up: float = setting(0.6, "...and returns in this time after it")
    hold: float = setting(1.2, "it stays quiet in pauses shorter than this; constant fading is distracting")


@dataclass
class Settings:
    """Everything in voice_over.json."""
    video: str = setting("", "the film, needed from the step fit on; paths are relative to this folder")
    track: str = setting("0:a:0", "its original soundtrack, counted as in ffmpeg: 0:a:0 is the first one")
    subtitles: str = setting("", "subtitles in the language of the voice; script.txt uses their numbers")
    cues: str = setting("", "cues.json, which says what is a text on the picture; may be left out")
    language: str = setting("", "language of the voice")
    model: str = setting("", "speech model of ElevenLabs; a scene can have its own: {model=...}")
    voice: str = setting("", "voice of all scenes that do not have their own: {voice=...}")
    voices: dict = setting(dict, "short names for voices: {\"anna\": \"identifier\"} allows {voice=anna}")
    voice_settings: dict = setting(dict, "sent with every request")
    pronunciation: dict = setting(dict, "words the voice should read as if they were written differently: "
                                        "{\"Nguyen\": \"Win\"}; the subtitles do not change")
    earlier: list = setting(list, "voice-over folders of other films, e.g. [\"../../*/voice\"]; a scene that "
                                  "comes back is taken from there. Folders next to this one are searched anyway")
    parallel: int = setting(3, "recordings made at the same time")
    credits_per_character: float = setting(0.4, "an estimate until the first recording shows the real price; "
                                                "0.4 is the price of eleven_v4 in December 2026")
    dollars_per_credit: float = setting(0.0002, "for showing the cost in money; it depends on the plan")
    fitting: Timing = setting(Timing, "see fitting.*")
    mix: Mixing = setting(Mixing, "see mix.*")


def _explanations(kind: type, prefix: str = "") -> dict[str, str]:
    result = {}
    for item in fields(kind):
        if is_dataclass(item.default_factory):
            result |= _explanations(item.default_factory, f"{item.name}.")
        else:
            result[prefix + item.name] = item.metadata["about"]
    return result


def _from_file(kind: type, values: dict, prefix: str = ""):
    """The settings with values from the file. A misspelt name is an error, not a silently used default."""
    known = {item.name: item for item in fields(kind)}
    unknown = [prefix + name for name in values if name not in known]
    if unknown:
        fail(f"{SETTINGS_FILE}: unknown setting {', '.join(unknown)}. Known: {', '.join(known)}")
    ready = {}
    for name, value in values.items():
        nested = known[name].default_factory
        ready[name] = _from_file(nested, value, f"{name}.") if is_dataclass(nested) else value
    return kind(**ready)


# ---------------------------------------------------------------- the folder

class Project:
    """Settings of one voice-over and the paths of its files."""

    def __init__(self, folder: Path, settings: Settings):
        self.folder, self.settings = folder, settings
        self.timing, self.mixing = settings.fitting, settings.mix
        self.language = language(settings.language)
        self.video = self._path(settings.video)
        self.subtitles = self._path(settings.subtitles)
        self.cues = self._path(settings.cues) if settings.cues else None
        self.settings_file = folder / SETTINGS_FILE
        self.script_file = folder / "script.txt"
        self.numbered_file = folder / "script.srt"
        self.recordings = folder / "recordings"
        self.listening_file = folder / "listening.json"
        self.plan_file = folder / "plan.json"
        self.words_file = folder / "words.json"
        self.voice_file = folder / "voice.flac"
        self.mix_file = folder / "mix.m4a"
        self.levels_file = folder / "mix.json"

    def _path(self, text: str) -> Path:
        return Path(os.path.normpath(self.folder / text))

    def need(self, path: Path, what: str) -> Path:
        """The path, if the file is there; otherwise a message saying where to correct it."""
        if not path.is_file():
            place = "" if path.is_dir() else f": {path}"        # an empty setting leads to the folder itself
            fail(f"No {what}{place}\nWrite the right path in {self.settings_file}")
        return path

    def other_folders(self) -> list[Path]:
        """Voice-overs of other films: the neighbours, and those that the setting "earlier" names."""
        own = self.folder.resolve()                         # it may not exist yet, so "../" is worked out here
        places = [os.path.normpath(os.path.join(glob.escape(str(own)), pattern))
                  for pattern in ("../*", *self.settings.earlier)]
        found = [Path(path).resolve() for place in places for path in sorted(glob.glob(place))]
        return [folder for folder in dict.fromkeys(found) if folder != own and (folder / SETTINGS_FILE).is_file()]

    def save(self) -> None:
        """Write the settings, with their explanations."""
        content = {"version": 1, **asdict(self.settings), "about": _explanations(Settings)}
        write_file(self.settings_file, json.dumps(content, ensure_ascii=False, indent=1) + "\n")


def open_project(folder: Path) -> Project:
    """An existing folder."""
    file = folder / SETTINGS_FILE
    if not file.is_file():
        fail(f"{folder} is not a voice-over folder (no {SETTINGS_FILE}). To start one:\n"
             f"  {command('new', folder)} --subtitles movie.de.srt --video movie.mkv")
    try:
        values = json.loads(file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        fail(f"{file}, line {error.lineno}: {error.msg}")
    values = {name: value for name, value in values.items() if name not in ("version", "about")}
    return Project(folder, _from_file(Settings, values))


def relative_to(folder: Path, file: Path) -> str:
    """Path from the folder to the file, so that both can be moved together; absolute on another drive."""
    try:
        return Path(os.path.relpath(file, folder)).as_posix()
    except ValueError:                                      # Windows: C: and D: have no common root
        return str(file.resolve())


# ---------------------------------------------------------------- the original soundtrack

def original_track(project: Project) -> dict:
    """What ffprobe says about the soundtrack chosen in the settings."""
    wanted, found = project.settings.track, streams(project.video, "audio")
    names = {f"0:a:{number}": stream for number, stream in enumerate(found)}
    names |= {f"0:{stream['index']}": stream for stream in found}
    if wanted not in names:
        fail(f"No audio track {wanted} in {project.video.name}. {describe_tracks(found)}", 2)
    return names[wanted]


def describe_tracks(found: list[dict]) -> str:
    """"Audio tracks: 0:a:0 jpn, 0:a:1 eng (Commentary)"."""
    parts = []
    for number, stream in enumerate(found):
        tags = stream.get("tags", {})
        title = f" ({tags['title']})" if tags.get("title") else ""
        parts.append(f"0:a:{number} {tags.get('language', 'und')}{title}")
    return f"Audio tracks: {', '.join(parts) or 'none'}"


# ---------------------------------------------------------------- wording of messages

def counted(number: int, noun: str, ending: str = "s") -> str:
    """"1 scene", "2 scenes"."""
    return f"{number} {noun}{'' if number == 1 else ending}"


def command(step: str, folder: Path) -> str:
    """A command the reader can copy."""
    return f"voice_over.py {step} {shlex.quote(str(folder))}"
