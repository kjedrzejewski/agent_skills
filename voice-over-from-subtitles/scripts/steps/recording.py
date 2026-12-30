"""recording.py -- the step "record": what has to be recorded, what is there already, and making the rest.

  takes           the recordings the script needs, one for every scene
  load            a finished recording: <key>.mp3 (or another sound file) in recordings/, and <key>.json
  borrow          copies recordings of the same scenes from the voice-overs of other films
  record          makes what is missing and saves every recording at once

The key of a recording is computed from everything that shapes its sound: text, voice, model and settings. So
a scene that has not changed is never recorded, or paid for, a second time.

A recording can also be made elsewhere, by another service or by a person: a sound file under the name that
the step "status" shows is enough. If the times of the words are known, they go into <key>.json next to it:
{"words": [["Good", 0.0, 0.31], ["evening.", 0.35, 0.9]]}. Otherwise the step "listen" finds them.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

from common.system import fail, remove_appledouble, write_file

from .elevenlabs import OPTIONS, ElevenLabs, RecordingError, Refusal, Speech, Take, timed_words
from .project import Project, counted
from .script import Scene, Script, spoken, tokens

SOUND_FILES = (".mp3", ".wav", ".flac", ".m4a", ".ogg", ".opus", ".aiff")

# ---------------------------------------------------------------- what has to be recorded

def takes(project: Project, script: Script) -> list[Take]:
    """Everything the script needs, in its order."""
    return [_take(project, scene) for scene in script.scenes]


def _take(project: Project, scene: Scene) -> Take:
    settings, options = project.settings, dict(scene.options)
    voice, model = options.pop("voice", settings.voice), options.pop("model", settings.model)
    voice = settings.voices.get(voice, voice)
    if unknown := [name for name in options if name not in OPTIONS]:
        fail(f"Scene {scene.name}: unknown setting {', '.join(unknown)} in braces. "
             f"Known: voice, model, {', '.join(OPTIONS)}")
    values = settings.voice_settings | {name: _number(value) for name, value in options.items()}
    text = _joined(scene, understands_tags(model))
    shaping = [text, voice, model, values, project.language.code]
    key = hashlib.sha1(json.dumps(shaping, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]
    return Take(scene, text, voice, model, values, key)


def understands_tags(model: str) -> bool:
    """Whether [calm] works as an instruction. Older models would read it aloud, so they do not get it."""
    version = re.match(r"eleven_v(\d+)", model)
    return bool(version) and int(version[1]) >= 3


def _joined(scene: Scene, tags: bool) -> str:
    """The text of one recording. Between speakers there is a pause, so that the voice starts anew."""
    pause = " [pause]\n\n" if tags else "\n\n"
    text = ""
    for sentence in scene.sentences:
        text += (" " if sentence.goes_on else pause) if text else ""
        text += sentence.text if tags else spoken(sentence.text)
    return text


def _number(text: str) -> int | float | str:
    """"0.5" -> 0.5, "2" -> 2; other texts stay as they are."""
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass
    return text


def chosen(script: Script, only: str) -> set[str]:
    """Scene names from "S04,S07"; empty = all of them."""
    names = {name.strip() for name in only.split(",") if name.strip()}
    everything = [scene.name for scene in script.scenes]
    if unknown := names - set(everything):
        fail(f"No such scene: {', '.join(sorted(unknown))}. Scenes: {', '.join(everything)}", 2)
    return names or set(everything)


# ---------------------------------------------------------------- the folder with recordings

def load(project: Project, take: Take) -> dict | None:
    """Description of a finished recording, or None. Its field "times" says where the word times come from:
    "service", "estimated" (from the sound) or "" (there are none yet; "listen" will find them)."""
    sounds = (f"{take.key}{extension}" for extension in SOUND_FILES)
    sound = next((name for name in sounds if (project.recordings / name).is_file()), None)
    if not sound:
        return None
    file = project.recordings / f"{take.key}.json"
    description = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    if "times" in description:
        return description
    words = _words_from_elsewhere(description.get("words") or [], take)
    return {"text": take.text, "sound": sound, "cost": 0.0,
            "times": "service" if words else "", "words": words}


def _words_from_elsewhere(words: list, take: Take) -> list[list] | None:
    """Word times of a recording made elsewhere, each [word, start, end] or {"text": ..., "start": ...,
    "end": ...}. None if they do not belong to this text."""
    rows = [(word["text"], word["start"], word["end"]) if isinstance(word, dict) else word for word in words]
    timed = timed_words((f"{text} ", start, end) for text, start, end in rows)
    return timed if [word for word, _, _ in timed] == tokens(take.text) else None


def missing_takes(project: Project, all_takes: list[Take]) -> list[Take]:
    """Takes without a recording; a scene that appears twice needs only one."""
    return list({take.key: take for take in all_takes if not load(project, take)}.values())


def save_description(project: Project, key: str, recording: dict) -> None:
    write_file(project.recordings / f"{key}.json", json.dumps(recording, ensure_ascii=False) + "\n")


def _store(project: Project, take: Take, speech: Speech) -> None:
    """Sound first, description last: a recording with a description is complete."""
    sound = write_file(project.recordings / f"{take.key}.mp3", speech.sound)
    words = speech.words
    if words and [word for word, _, _ in words] != tokens(take.text):
        words = None                                # the service changed the text; "listen" can help later
    save_description(project, take.key, {
        "scene": take.name, "text": take.text, "voice": take.voice, "model": take.model,
        "settings": take.settings, "sound": sound.name, "cost": speech.cost,
        "times": "service" if words else "", "words": words})


def borrow(project: Project, script: Script) -> None:
    """Copy recordings with the same text, voice and settings from the voice-overs of other films: the same
    advertisement or announcement in several films is recorded, and paid for, only once."""
    copied: Counter[str] = Counter()
    missing = missing_takes(project, takes(project, script))
    others = [folder / "recordings" for folder in project.other_folders()] if missing else []
    for take in missing:
        for folder in others:
            description = folder / f"{take.key}.json"
            if not description.is_file():
                continue
            sound = folder / json.loads(description.read_text(encoding="utf-8"))["sound"]
            if sound.is_file():
                write_file(project.recordings / sound.name, sound.read_bytes())
                write_file(project.recordings / description.name, description.read_bytes())
                copied[f"{folder.parent.parent.name}/{folder.parent.name}"] += 1
                break
    for name, count in copied.items():
        print(f"{counted(count, 'recording')} with the same text and voice copied from {name}")


# ---------------------------------------------------------------- cost

def credits_per_character(project: Project, all_takes: list[Take]) -> tuple[float, bool]:
    """Price of one character, and whether it comes from recordings already made or only from the settings."""
    paid = [r for take in all_takes if (r := load(project, take)) and r["cost"]]
    if not paid:
        return project.settings.credits_per_character, False
    return sum(r["cost"] for r in paid) / sum(len(r["text"]) for r in paid), True


def cost_text(project: Project, all_takes: list[Take], missing: list[Take]) -> str:
    """"1286 characters, about 514 credits or $0.10 (...)"; tags in brackets are paid for as well."""
    characters = sum(len(take.text) for take in missing)
    price, known = credits_per_character(project, all_takes)
    basis = "price of the recordings made so far" if known else "estimate, exact after the first recording"
    return f"{characters} characters, about {in_money(project, characters * price)} ({basis})"


def in_money(project: Project, credits: float) -> str:
    """"514 credits or $0.10"."""
    return f"{credits:.0f} credits or ${credits * project.settings.dollars_per_credit:.2f}"


# ---------------------------------------------------------------- the step

def record(project: Project, script: Script, only: str, agreed: bool) -> int:
    """The step "record". Returns 3 when the user has to agree to a cost, or decide about a refused text."""
    service, scenes, all_takes = ElevenLabs(project), chosen(script, only), takes(project, script)
    missing = missing_takes(project, [take for take in all_takes if take.name in scenes])
    if not missing:
        print(f"Nothing to record: {only or 'all scenes'} ready.")
        return 0
    names = {identifier: name for name, identifier in project.settings.voices.items()}
    voices = sorted({names.get(take.voice, take.voice) or "default" for take in missing})
    print(f"To record: {counted(len(missing), 'scene')}, {cost_text(project, all_takes, missing)}; "
          f"voice: {', '.join(voices)}", flush=True)
    if not agreed:
        print("Nothing was recorded, because this costs money. "
              "When the user agrees, run the same command with --yes.")
        return 3
    service.check()
    refused, failed = _record_all(project, service, missing)
    remove_appledouble(project.recordings)
    if refused:
        print("\nThe service refused these texts because of its content rules. Do not divide or reword them "
              "to get\nthem through. Tell the user, who decides: another voice, another service, or no voice.")
        return 3
    return 1 if failed else 0


def _record_all(project: Project, service: ElevenLabs, missing: list[Take]) -> tuple[bool, bool]:
    """Several recordings at a time. Every thread saves its own result, and an interruption waits for requests
    that are under way, because they are paid for already. Returns (any refused, any failed)."""
    stop = threading.Event()                        # no new requests from now on
    refused = failed = explained = False
    done = 0

    def one(take: Take) -> float | None:
        if stop.is_set():
            return None
        try:
            speech = service.speak(take, stop)
            _store(project, take, speech)
        except Exception as error:                  # only a problem with this one text lets the others go on
            if not isinstance(error, RecordingError) or error.for_all:
                stop.set()
            raise
        return speech.cost

    with ThreadPoolExecutor(max(1, project.settings.parallel)) as queue:
        jobs = {queue.submit(one, take): take.name for take in missing}
        try:
            for job in as_completed(jobs):
                error = job.exception()
                if isinstance(error, RecordingError):
                    refused, failed = refused or isinstance(error, Refusal), True
                    if not (error.for_all and explained):
                        print(f"  NOT RECORDED {error}", flush=True)
                    explained = explained or error.for_all
                elif job.result() is not None:
                    done += 1
                    print(f"  {jobs[job]} recorded ({done} of {counted(len(jobs), 'scene')})", flush=True)
        except KeyboardInterrupt:
            print("Stopping. Requests that are under way are still saved; the same command continues later.",
                  flush=True)
            stop.set()
            failed = True
    total = sum(job.result() or 0.0 for job in jobs if not job.exception())
    still = ", ".join(take.name for take in missing_takes(project, missing))
    print(f"Cost: {in_money(project, total)}. "
          + (f"Still missing: {still}" if still else "Everything asked for is recorded."))
    return refused, failed
