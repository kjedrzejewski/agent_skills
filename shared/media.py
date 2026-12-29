"""media.py -- ffmpeg and ffprobe, frames and audio samples as numpy arrays, times and regions.

  run, probe, streams, duration, video_info     ffmpeg calls with readable errors; what a file contains
  picture_shape(file)                           size of the picture and shape of its pixels
  frames(file, …)                               (time, picture) for every frame, sampled frames or keyframes
  audio(file, …)                                samples of one track, aligned to the start of the file
  clock, parse_time, parse_region               "1:02:03.5" and "10%:80%:80%:15%"

Times are seconds from the start of the file, the same scale a player shows.
"""
from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from queue import Queue
from typing import Iterator

from .system import fail


# ---------------------------------------------------------------- ffmpeg and ffprobe

def tool(name: str) -> str:
    """Path of a program. A variable selects another build, e.g. FFMPEG=/opt/ffmpeg/bin/ffmpeg."""
    chosen = os.environ.get(name.upper().replace("-", "_"))
    path = shutil.which(chosen or name)
    if not path:
        where = f"The variable {name.upper()} says {chosen}, but there" if chosen else "Here"
        fail(f"{where} is no program \"{name}\". Install it or point to it with the variable {name.upper()}.\n"
             f"scripts/check_setup.py shows how to install it on this system.")
    return path


def run(command: list, stdin: bytes | None = None, check: bool = True) -> subprocess.CompletedProcess:
    """Run a program and return its output as bytes; a failure stops with the command and its message."""
    arguments = [str(a) for a in command]
    if arguments[0] in ("ffmpeg", "ffprobe"):
        arguments[0] = tool(arguments[0])
    source = {"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}
    result = subprocess.run(arguments, capture_output=True, **source)
    if check and result.returncode:
        message = result.stderr.decode("utf-8", "replace").strip()[-1500:]
        fail(f"FAILED ({result.returncode}): {' '.join(arguments)[:400]}\n{message}")
    return result


def ffmpeg_version() -> tuple[int, int]:
    """Major and minor version; a development build ("N-12345") counts as the newest."""
    text = run(["ffmpeg", "-hide_banner", "-version"]).stdout.decode("utf-8", "replace")
    match = re.search(r"ffmpeg version n?(\d+)\.(\d+)", text)
    return (int(match[1]), int(match[2])) if match else (99, 0)


def has_encoder(name: str) -> bool:
    """Whether this ffmpeg build has an encoder, e.g. "libx265"."""
    text = run(["ffmpeg", "-hide_banner", "-encoders"]).stdout.decode("utf-8", "replace")
    return re.search(rf"^\s*[A-Z.]+\s+{re.escape(name)}\s", text, re.M) is not None


@functools.lru_cache(maxsize=64)
def _probe(path: str, _modified: float) -> dict:
    command = ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-show_chapters", "-of", "json", path]
    return json.loads(run(command).stdout)


def probe(path: str | Path) -> dict:
    """What ffprobe says about the file: {"format": …, "streams": […], "chapters": […]}."""
    path = Path(path)
    if not path.is_file():
        fail(f"No such file: {path}")
    return _probe(str(path), path.stat().st_mtime)


def streams(path: str | Path, kind: str) -> list[dict]:
    """Streams of one kind ("video", "audio", "subtitle", "attachment") in file order.

    Cover art is stored as a video stream too, but it is not the picture of the film, so it is left out."""
    return [s for s in probe(path)["streams"] if s.get("codec_type") == kind
            and not (kind == "video" and s.get("disposition", {}).get("attached_pic"))]


def duration(path: str | Path) -> float:
    """Length of the file in seconds."""
    info = probe(path)
    values = [info["format"].get("duration")] + [s.get("duration") for s in info["streams"]]
    numbers = [float(v) for v in values if v not in (None, "N/A")]
    return max(numbers) if numbers else 0.0


@dataclass(frozen=True)
class Video:
    """The picture stream of a film."""
    index: int              # stream number inside the file
    codec: str              # "h264", "hevc", "av1"…
    width: int              # of the upright picture: phones store it lying on its side, with a note to turn it
    height: int
    fps: Fraction           # nominal frame rate, exact (24000/1001, not 23.976)
    duration: float         # seconds
    start: float            # time stamp of the first frame inside the file; usually 0
    pix_fmt: str            # "yuv420p", "yuv420p10le"…


def video_info(path: str | Path) -> Video:
    """Description of the first real video stream."""
    found = streams(path, "video")
    if not found:
        fail(f"No picture in the file: {path}")
    stream = found[0]
    fps = Fraction(0)
    for key in ("r_frame_rate", "avg_frame_rate"):
        numerator, _, denominator = stream.get(key, "0/0").partition("/")
        if int(numerator or 0) and int(denominator or 0):
            fps = Fraction(int(numerator), int(denominator))
            if fps <= 240:          # r_frame_rate is sometimes a clock (1000, 90000), not a frame rate
                break
    width, height = int(stream["width"]), int(stream["height"])
    if lies_on_its_side(stream):
        width, height = height, width
    return Video(index=int(stream["index"]), codec=stream.get("codec_name", "?"), width=width, height=height,
                 fps=fps, duration=duration(path), start=float(stream.get("start_time") or 0),
                 pix_fmt=stream.get("pix_fmt", "?"))


def turn_of(stream: dict) -> int:
    """Degrees by which a player has to turn the picture."""
    return next((data["rotation"] for data in stream.get("side_data_list", []) if "rotation" in data), 0)


def lies_on_its_side(stream: dict) -> bool:
    return round(turn_of(stream) / 90) % 2 == 1


@dataclass(frozen=True)
class Shape:
    """Size of the upright picture. `pixel` is the width of one pixel relative to its height: 1 almost
    everywhere, something else on DVDs and in some television recordings."""
    width: int
    height: int
    pixel: float


def picture_shape(path: str | Path) -> Shape:
    """How a player shows the picture."""
    info, stream = video_info(path), streams(path, "video")[0]
    across, _, down = stream.get("sample_aspect_ratio", "1:1").partition(":")
    known = across.isdigit() and down.isdigit() and int(across) and int(down)       # "0:1" means "not known"
    pixel = int(across) / int(down) if known else 1.0
    return Shape(info.width, info.height, 1 / pixel if lies_on_its_side(stream) else pixel)


@functools.lru_cache(maxsize=16)
def _hwaccel(path: str) -> tuple[str, ...]:
    choice = os.environ.get("HWACCEL", "auto")
    if choice == "none" or video_info(path).width < 1280:       # small pictures decode faster on the processor
        return ()
    trial = subprocess.run([tool("ffmpeg"), "-v", "error", "-nostdin", "-hwaccel", choice, "-i", path,
                            "-map", "0:v:0", "-frames:v", "3", "-f", "null", "-"], capture_output=True)
    return ("-hwaccel", choice) if trial.returncode == 0 and not trial.stderr.strip() else ()


def hwaccel_args(path: str | Path) -> list[str]:
    """ffmpeg arguments for hardware decoding if it works for this file, otherwise an empty list.

    The variable HWACCEL overrides it: "auto" (default), "none" or a name from `ffmpeg -hwaccels`."""
    return list(_hwaccel(str(path)))


# ---------------------------------------------------------------- frames and samples

def frames(path: str | Path, start: float = 0.0, end: float | None = None, fps: float | Fraction | None = None,
           region: tuple[int, int, int, int] | None = None, size: tuple[int, int] | None = None,
           pix_fmt: str = "rgb24", keyframes_only: bool = False) -> Iterator[tuple[float, "object"]]:
    """Yield (time, picture as a numpy array).

    fps             sampling: the picture visible at start + k/fps; None = every frame with its own time
    region          part of the picture (x, y, width, height) in source pixels
    size            (width, height) after scaling
    pix_fmt         "rgb24", "bgr24" (height × width × 3) or "gray" (height × width)
    keyframes_only  a very fast look at the whole film, one picture every few seconds
    """
    import numpy as np
    info = video_info(path)
    end = info.duration if end is None else min(end, info.duration)
    filters, lead = [], 0.0
    if fps:                                     # start a little earlier: exact seeking drops the frame that is
        lead = min(start, 1.0)                  # already on screen, and the first sample needs it
        filters.append(f"fps={Fraction(fps).limit_denominator(100000)}:start_time={lead:.6f}:round=up")
    width, height = info.width, info.height
    if region:
        x, y, width, height = region
        filters.append(f"crop={width}:{height}:{x}:{y}")
    if size:
        width, height = size
        filters.append(f"scale={width}:{height}:flags=area")
    filters.append(f"format={pix_fmt}")
    if not fps:
        filters.append("showinfo")              # prints the time of every frame to stderr
    command = [tool("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error" if fps else "info",
               *(["-skip_frame", "nokey"] if keyframes_only else hwaccel_args(path)),
               *(["-ss", f"{start - lead:.6f}"] if start > lead else []), "-t", f"{max(0.0, end - start + lead):.6f}",
               "-i", str(path), "-map", f"0:{info.index}", "-vf", ",".join(filters), "-fps_mode", "passthrough",
               "-f", "rawvideo", "-"]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    times: Queue = Queue()
    messages: list[str] = []

    def read_stderr() -> None:
        for line in process.stderr:
            text = line.decode("utf-8", "replace")
            match = re.search(r"\bpts_time:\s*(-?[\d.]+)", text)
            if match:
                times.put(float(match[1]))
            elif fps:
                messages.append(text)
        times.put(None)

    threading.Thread(target=read_stderr, daemon=True).start()
    shape = (height, width) if pix_fmt == "gray" else (height, width, 3)
    frame_bytes = width * height * (1 if pix_fmt == "gray" else 3)
    number = 0
    try:
        while len(raw := process.stdout.read(frame_bytes)) == frame_bytes:
            time = float(start + (number / fps if fps else (times.get() or 0.0)))
            if time >= end - 1e-9:
                return
            yield time, np.frombuffer(raw, np.uint8).reshape(shape)
            number += 1
        if process.wait() and messages:
            fail(f"ffmpeg stopped reading {Path(path).name}:\n" + "".join(messages)[-1200:])
    finally:
        if process.poll() is None:
            process.kill()
        process.stdout.close()
        process.wait()


def audio(path: str | Path, stream: str = "0:a:0", start: float = 0.0, end: float | None = None,
          rate: int = 16000, channels: int = 1) -> "object":
    """Samples as float32 (−1…1): (samples,) for mono, (samples, channels) otherwise.

    Sample 0 is the moment `start` of the file, also when the audio track begins later than the picture."""
    import numpy as np
    tracks = len(streams(path, "audio"))
    number = re.fullmatch(r"0:a:(\d+)", stream)
    if number and int(number[1]) >= tracks:
        fail(f"{Path(path).name} has no sound track {stream}"
             + (f"; the last one is 0:a:{tracks - 1}" if tracks else ", because it has no sound"), 2)
    command = ["ffmpeg", "-v", "error", "-nostdin", *(["-ss", f"{start:.6f}"] if start > 0 else []),
               *(["-t", f"{end - start:.6f}"] if end is not None else []), "-i", path, "-map", stream, "-vn",
               "-af", "aresample=async=1:first_pts=0", "-ac", channels, "-ar", rate, "-f", "f32le", "-"]
    samples = np.frombuffer(run(command).stdout, np.float32)
    return samples if channels == 1 else samples.reshape(-1, channels)


# ---------------------------------------------------------------- times and regions

def clock(seconds: float, decimals: int = 0) -> str:
    """75.5 -> "1:15"; clock(75.5, 2) -> "1:15.50"; from one hour up "1:02:03"."""
    sign, seconds = ("-", -seconds) if seconds < 0 else ("", seconds)
    total = round(seconds, decimals) if decimals else int(seconds + 0.5)
    hours, rest = divmod(total, 3600)
    minutes, rest = divmod(rest, 60)
    tail = f"{rest:0{3 + decimals}.{decimals}f}" if decimals else f"{int(rest):02d}"
    return f"{sign}{int(hours)}:{int(minutes):02d}:{tail}" if hours else f"{sign}{int(minutes)}:{tail}"


def parse_time(text: str | float) -> float:
    """"1:02:03.5", "02:03,5" or "123.5" -> seconds."""
    if isinstance(text, (int, float)):
        return float(text)
    clean = text.strip().replace(",", ".")
    sign = -1.0 if clean.startswith("-") else 1.0
    try:
        parts = [float(part) for part in clean.lstrip("+-").split(":")]
    except ValueError:
        fail(f"Cannot read the time \"{text}\" (examples: 83.5, 1:23.5, 0:01:23.5)")
    return sign * functools.reduce(lambda total, part: total * 60 + part, parts, 0.0)


def parse_region(text: str, width: int, height: int) -> tuple[int, int, int, int]:
    """"x:y:width:height" in pixels or percent of the picture ("5%:80%:90%:18%") -> pixels inside the picture."""
    parts = [re.fullmatch(r"\s*(-?[\d.]+)(%?)\s*", part) for part in text.split(":")]
    if len(parts) != 4 or not all(parts):
        fail(f"Region \"{text}\": expected x:y:width:height, in pixels or percent", 2)
    x, y, w, h = (round(float(part[1]) * (whole / 100 if part[2] else 1))
                  for part, whole in zip(parts, (width, height, width, height)))
    if w < 2 or h < 2 or x > width - 2 or y > height - 2:
        fail(f"Region \"{text}\" is empty or lies outside the picture, which has {width}x{height} pixels", 2)
    x, y = max(0, x), max(0, y)
    return x, y, min(w, width - x), min(h, height - y)
