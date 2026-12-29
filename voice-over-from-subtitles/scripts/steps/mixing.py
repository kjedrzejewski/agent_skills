"""mixing.py -- the voice over the quieter original.

  write_voice    voice.flac: every sentence in its place, silence in between
  duck_curve     how loud the original is at every moment
  mix            the step: voice.flac, the mix, and the levels that were used (mix.json)

The voice is made as loud as the original was, whatever the level of the recordings (EBU R128, silence does
not count). The original gets quieter smoothly before the voice, returns more slowly after it, and stays quiet
in short pauses, so that the background does not flicker.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from common.media import run, tool
from common.results import put_in_place, run_ffmpeg, unfinished_name
from common.system import Progress, fail, write_file

from .project import Mixing, Project, counted, original_track
from .sound import RATE, samples

SOFT_EDGE = 0.012               # [s] fade at both ends of a sentence, so that a cut does not click
SOFT_PAUSE = 0.004              # [s] the same around a changed pause
MARGIN = 0.05                   # [s] the original is fully quiet this long before and after the voice
CURVE_RATE = 4410               # values per second of the duck curve; it changes slowly
SILENT = -60.0                  # [LUFS] a track quieter than this gives no level to compare with
GAIN_LIMITS = (-10.0, 15.0)     # [dB] a larger change would mean that a measurement went wrong
VOICE_PEAK, MIX_PEAK = 0.794, 0.891     # -2 dB and -1 dB below the maximum: no distortion after encoding
AAC = ["-c:a", "aac", "-b:a", "192k"]


# ---------------------------------------------------------------- the voice alone

def _fade(sound: np.ndarray, seconds: float, at_start: bool = True, at_end: bool = True) -> None:
    length = min(int(seconds * RATE), len(sound))
    if at_start and length:
        sound[:length] *= np.linspace(0, 1, length, dtype=np.float32)
    if at_end and length:
        sound[-length:] *= np.linspace(1, 0, length, dtype=np.float32)


def _change_pauses(sound: np.ndarray, pauses: list) -> np.ndarray:
    """Take something out of the middle of a pause, or put silence there."""
    parts, position = [], 0
    for middle, change in pauses:
        removed, added = int(max(0.0, -change) * RATE), int(max(0.0, change) * RATE)
        end = int(middle * RATE) - removed // 2
        before = sound[position:end]
        _fade(before, SOFT_PAUSE, at_start=False)
        position = end + removed
        _fade(sound[position:], SOFT_PAUSE, at_end=False)
        parts += [before, np.zeros(added, np.float32)]
    return np.concatenate([*parts, sound[position:]])


def sentence_sound(recording: np.ndarray, sentence: dict) -> np.ndarray:
    """One sentence of the plan as it is heard in the film."""
    first, last = (round(moment * RATE) for moment in sentence["cut"])
    sound = recording[first:last].copy()
    _fade(sound, SOFT_EDGE)
    sound = _change_pauses(sound, sentence["pauses"])
    if abs(sentence["tempo"] - 1) < 0.001:
        return sound
    raw = ["-f", "f32le", "-ar", RATE, "-ac", 1]
    faster = run(["ffmpeg", "-v", "error", *raw, "-i", "-", "-af", f"atempo={sentence['tempo']}", *raw, "-"],
                 stdin=sound.tobytes()).stdout
    return np.frombuffer(faster, np.float32)


def _voice_pieces(project: Project, plan: dict) -> Iterator[np.ndarray]:
    """Silence, sentence, silence, sentence... until the end of the film. Only one recording at a time is in
    memory, however long the film is."""
    position, film_end = 0, round(plan["film_length"] * RATE)
    name, recording = "", np.zeros(0, np.float32)
    for sentence in plan["sentences"]:
        if sentence["recording"] != name:
            name = sentence["recording"]
            recording = samples(project.need(project.recordings / name, "recording"))
        start = round(sentence["start"] * RATE)
        yield from _silence(start - position)
        sound = sentence_sound(recording, sentence)[:max(0, film_end - start)]
        yield sound
        position = max(position, start) + len(sound)
    yield from _silence(film_end - position)


def _silence(length: int) -> Iterator[np.ndarray]:
    minute = 60 * RATE
    for start in range(0, length, minute):
        yield np.zeros(min(minute, length - start), np.float32)


def write_voice(project: Project, plan: dict) -> None:
    """voice.flac: lossless, and silence takes no room in it."""
    unfinished = unfinished_name(project.voice_file)
    encoder = subprocess.Popen(
        [tool("ffmpeg"), "-y", "-v", "error", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "-",
         "-sample_fmt", "s16", str(unfinished)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    for piece in _voice_pieces(project, plan):
        encoder.stdin.write(piece.astype("<f4").tobytes())
    message = encoder.communicate()[1].decode("utf-8", "replace")
    if encoder.returncode:
        fail(f"ffmpeg could not write {project.voice_file.name}:\n{message}")
    put_in_place(unfinished, project.voice_file)


# ---------------------------------------------------------------- levels

def duck_curve(plan: dict, mixing: Mixing) -> tuple[np.ndarray, int]:
    """Factor for the original at every moment (CURVE_RATE per second), and how many times it gets quieter."""
    spans: list[list[float]] = []                               # stretches in which the original stays quiet
    for begins, ends in (stretch for sentence in plan["sentences"] for stretch in _spoken(sentence)):
        start, end = begins - MARGIN, ends + MARGIN
        if spans and start - spans[-1][1] < mixing.hold:
            spans[-1][1] = end
        else:
            spans.append([start, end])
    length = round((plan["film_length"] + 1) * CURVE_RATE)
    depth = np.zeros(length, np.float32)                        # 0 = as it was, 1 = as quiet as `duck` says
    for start, end in spans:
        first = max(0, int((start - mixing.fade_down - MARGIN) * CURVE_RATE))
        last = min(length, int((end + mixing.fade_up + MARGIN) * CURVE_RATE))
        time = np.arange(first, last) / CURVE_RATE
        down = np.clip((time - start) / max(mixing.fade_down, 0.001) + 1, 0, 1)
        up = np.clip((time - end) / max(mixing.fade_up, 0.001), 0, 1)
        shape = np.minimum(0.5 - 0.5 * np.cos(np.pi * down), 0.5 + 0.5 * np.cos(np.pi * up))
        depth[first:last] = np.maximum(depth[first:last], shape)
    return 10 ** (mixing.duck * depth / 20), len(spans)


def _spoken(sentence: dict) -> Iterator[tuple[float, float]]:
    """Beginning and end of a sentence, or of its parts where the voice waits for the person on screen."""
    begin = sentence["start"]
    for start, end in sentence.get("silent", []):
        yield begin, start
        begin = end
    yield begin, sentence["end"]


def loudness(file: Path, track: str) -> float:
    """Loudness of a track in LUFS, as heard in stereo."""
    command = ["ffmpeg", "-hide_banner", "-nostats", "-i", file, "-map", track, "-af",
               "aformat=channel_layouts=stereo,ebur128=framelog=verbose", "-f", "null", "-"]
    report = run(command).stderr.decode("utf-8", "replace")
    return float(re.findall(r"\bI:\s*(\S+) LUFS", report)[-1])


def voice_gain(original: float, voice: float, level: float) -> float:
    """Change of the voice [dB] that makes it as loud as the original was, plus `level`."""
    if not all(math.isfinite(value) and value > SILENT for value in (original, voice)):
        return 0.0
    return min(max(original + level - voice, GAIN_LIMITS[0]), GAIN_LIMITS[1])


def _limiter(peak: float) -> str:
    """Keeps peaks below a value. The filter looks ahead, which delays the sound; newer ffmpeg undoes that."""
    options = run(["ffmpeg", "-hide_banner", "-h", "filter=alimiter"]).stdout
    exact = ":latency=1" if b"latency" in options else ""
    return f"alimiter=limit={peak}:attack=5:release=50:level=disabled{exact}"


def remember_levels(project: Project, duck: float | None, level: float | None) -> None:
    """Levels from the command line go into the settings, so that "embed" uses the same ones."""
    if duck is not None:
        project.mixing.duck = duck
    if level is not None:
        project.mixing.level = level
    if duck is not None or level is not None:
        project.save()


# ---------------------------------------------------------------- the step

def mix(project: Project, plan: dict, output: Path | None, overwrite: bool) -> int:
    """The step "mix". Without `output` the mix stays in the folder, for the step "embed"; with it, it is a
    copy for other programs."""
    if output and output.exists() and not overwrite:
        fail(f"{output} exists already; add --overwrite to replace it", 2)
    if not output and is_current(project, plan):
        print(f"{project.mix_file} is up to date")
        return 0
    film = project.need(project.video, "film")
    original_track(project)                                     # stops here if there is no such track
    write_voice(project, plan)
    original, voice = loudness(film, project.settings.track), loudness(project.voice_file, "0:a:0")
    gain = voice_gain(original, voice, project.mixing.level)
    curve, times = duck_curve(plan, project.mixing)
    _write_mix(project, curve, gain, output or project.mix_file, plan["film_length"])
    if not output:
        levels = {"made_from": mix_state(project, plan), "original_lufs": original, "voice_lufs": voice,
                  "voice_gain_db": round(gain, 2), "duck_db": project.mixing.duck, "times_quieter": times}
        write_file(project.levels_file, json.dumps(levels, indent=1) + "\n")
    print(f"{output or project.mix_file}\n"
          f"  original {original:.1f} LUFS, recordings {voice:.1f} LUFS: voice changed by {gain:+.1f} dB\n"
          f"  original {-project.mixing.duck:g} dB quieter under the voice, in {counted(times, 'stretch', 'es')}")
    return 0


def mix_state(project: Project, plan: dict) -> str:
    """Changes whenever the mix would."""
    mixing = project.mixing
    parts = [plan["sentences"], mixing.duck, mixing.level, mixing.fade_down, mixing.fade_up, mixing.hold]
    return hashlib.sha1(json.dumps(parts).encode()).hexdigest()[:12]


def is_current(project: Project, plan: dict) -> bool:
    """Whether mix.m4a and voice.flac were made from this plan and these settings."""
    if not all(file.is_file() for file in (project.levels_file, project.mix_file, project.voice_file)):
        return False
    levels = json.loads(project.levels_file.read_text(encoding="utf-8"))
    return levels["made_from"] == mix_state(project, plan)


def _write_mix(project: Project, curve: np.ndarray, gain: float, target: Path, seconds: float) -> None:
    """One ffmpeg run: sound of the film times curve, plus voice. Limiters keep both below the maximum."""
    rate = 44100 if original_track(project).get("sample_rate") == "44100" else 48000
    stereo = f"aformat=sample_fmts=fltp:sample_rates={rate}:channel_layouts=stereo"
    graph = ";".join([
        f"[{project.settings.track}]aresample=async=1:first_pts=0,{stereo}[original]",
        f"[2:a]aresample={rate},pan=stereo|c0=c0|c1=c0,aformat=sample_fmts=fltp[curve]",
        "[original][curve]amultiply[quieter]",
        f"[1:a]{stereo},volume={gain:.2f}dB,{_limiter(VOICE_PEAK)}[voice]",
        f"[quieter][voice]amix=inputs=2:normalize=0:duration=longest,{_limiter(MIX_PEAK)}[mix]",
    ])
    codec = AAC if target.suffix.lower() in (".m4a", ".mp4", ".mka") else []
    unfinished = unfinished_name(target)
    try:
        with tempfile.TemporaryDirectory(prefix="voice-over-") as folder:
            curve_file = Path(folder) / "curve.f32"
            curve.astype("<f4").tofile(curve_file)
            run_ffmpeg(["-i", project.video, "-i", project.voice_file,
                        "-f", "f32le", "-ar", CURVE_RATE, "-ac", 1, "-i", curve_file,
                        "-filter_complex", graph, "-map", "[mix]", *codec, unfinished],
                       Progress("mixing", seconds), counts="seconds")
        put_in_place(unfinished, target)
    finally:
        unfinished.unlink(missing_ok=True)
