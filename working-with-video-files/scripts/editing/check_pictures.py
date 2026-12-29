"""check_pictures.py -- pictures around the joins of a finished film, compared with the sources.

  check_joins(film, parts, encoded_all, result)     list of problems
  expected_frames(parts)                            numbers of all frames the result should have

Copied frames must be the same to the last bit, so their checksums are compared. Encoded ones only look the
same: a small grey copy of each is compared with its original and with the neighbours of the original, which
also shows a shift by a single frame. Every place is found by a jump into the file, like in a player.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import numpy as np

from common.media import clock, frames, run, tool

from .film import Film, Source
from .look import common_look, place_in_frame
from .parts import Part, Stretch

AROUND = 1.0                    # seconds checked before and after every join
SMALL = (96, 54)                # size at which encoded pictures are compared with their originals
OTHER_PICTURE = 8.0             # average difference of brightness (0 to 255) that encoding never causes
BLACK = 4.0                     # average brightness of a picture that counts as black
BUSY_TRIES = 3                  # graphics hardware is shared with other programs and may refuse for a moment
MOST_SHOWN = 6                  # checked places named in the summary


# ---------------------------------------------------------------- which places

def expected_frames(parts: list[Part]) -> np.ndarray:
    """In file order. A copied part keeps a frame that its source lacks or repeats as it is."""
    return np.concatenate([part.position + (part.order if part.copied else np.arange(part.count))
                           for part in parts])


def _windows(film: Film, parts: list[Part]) -> list[tuple[int, int]]:
    """Stretches of the result around all places where something was joined, without overlaps."""
    around = max(2, round(AROUND * film.fps))
    joints = {part.position for part in parts} | {film.count}
    joints |= {position for run in film.runs for position in (run.position - run.black, run.position)}
    windows: list[tuple[int, int]] = []
    for joint in sorted(joints):
        start, end = max(0, joint - around), min(film.count, joint + around)
        if windows and start <= windows[-1][1]:
            start = windows.pop()[0]
        windows.append((start, end))
    return windows


def _inside(parts: list[Part], start: int, end: int) -> list[tuple[Part, Stretch, int, int, int]]:
    """What a window shows: (part, stretch, first frame in the result, first frame in the run, frames)."""
    found = []
    for part in parts:
        position = part.position
        for stretch in part.stretches:
            first, last = max(start, position), min(end, position + stretch.count)
            if first < last:
                found.append((part, stretch, first, stretch.offset + first - position, last - first))
            position += stretch.count
    return found


# ---------------------------------------------------------------- copied frames

def _hardware_works(path: Path) -> bool:
    """Whether graphics hardware can decode this file. HWACCEL=none switches this check off."""
    if os.environ.get("HWACCEL") == "none":
        return False
    methods = run(["ffmpeg", "-hide_banner", "-v", "error", "-hwaccels"]).stdout.decode().split(":")[-1]
    if not methods.strip():
        return False
    trial = [tool("ffmpeg"), "-v", "error", "-nostdin", "-hwaccel", "auto", "-i", str(path), "-map", "0:v:0",
             "-frames:v", "3", "-f", "null", "-"]
    results = (subprocess.run(trial, capture_output=True) for _ in range(BUSY_TRIES))
    return any(result.returncode == 0 and not result.stderr.strip() for result in results)


def _checksums(source: Source, first: int, count: int, hardware: bool = False) -> tuple[dict[int, str], str]:
    """Checksums of decoded frames by the number of the frame, and what the decoder had to say."""
    begin = source.seek_point(source.time(first))
    before = source.time(first) - begin                 # what is read before the first wanted frame
    filters = [f"trim=start={max(0.0, before - 0.5 / float(source.fps)):.6f}",
               f"format={source.video.pix_fmt}"]        # hardware arranges the same values in another way
    decoded = subprocess.run(
        [tool("ffmpeg"), "-v", "error", "-nostdin", *(["-hwaccel", "auto"] if hardware else []),
         "-ss", f"{begin:.6f}", "-i", str(source.path), "-map", f"0:{source.video.index}",
         "-vf", ",".join(filters), "-frames:v", str(count), "-fps_mode", "passthrough",
         "-enc_time_base", "1:90000", "-f", "framemd5", "-"], capture_output=True, text=True)
    sums = {}
    for line in decoded.stdout.splitlines():
        if not line.startswith("#"):
            fields = [field.strip() for field in line.split(",")]           # …, display time, …, checksum
            sums[first + round((int(fields[2]) / 90000 - before) * float(source.fps))] = fields[5]
    return sums, decoded.stderr.strip()


def _compare_copied(result: Source, start: int, end: int, originals: dict[int, str], expected: np.ndarray,
                    hardware: bool) -> list[str]:
    """Decode a window of the result: are all frames there, and are copied ones the same as in the source?"""
    problems: list[str] = []
    for _ in range(BUSY_TRIES if hardware else 1):
        sums, messages = _checksums(result, start, end - start, hardware)
        missing = np.setdiff1d(expected[(expected >= start) & (expected < end)], list(sums))
        different = [frame for frame, checksum in originals.items() if sums.get(frame, checksum) != checksum]
        problems = [messages[:300]] if messages else []
        if len(missing):
            problems.append(f"{len(missing)} frames missing, first {missing[0]}")
        if different:
            problems.append(f"{len(different)} copied frames look different, first {min(different)}")
        if not problems:
            break
    return [f"{'graphics hardware' if hardware else 'processor'}: {problem}" for problem in problems]


# ---------------------------------------------------------------- encoded frames

def _small_pictures(source: Source, start: float, count: int, fps: float,
                    region: tuple | None = None) -> dict[int, np.ndarray]:
    """Small grey copies of `count` frames from the moment `start` on, numbered from 0."""
    pictures = frames(source.path, source.seek_point(start), start + (count - 0.5) / fps, size=SMALL,
                      pix_fmt="gray", region=region)
    numbered = ((round((time - start) * fps), picture.astype(np.int16)) for time, picture in pictures)
    return {number: picture for number, picture in numbered if number >= 0}


def _compare_encoded(film: Film, stretch: Stretch, position: int, offset: int, count: int, result: Source,
                     encoded_all: bool) -> str:
    """Whether encoded frames show the right pictures; an empty text means yes."""
    fps, run_of_pieces = float(film.fps), stretch.run
    if run_of_pieces is None:
        pictures = _small_pictures(result, position / fps, count, fps)
        bright = max((float(picture.mean()) for picture in pictures.values()), default=0)
        return "black frames are not black" if bright > BLACK else ""

    source = run_of_pieces.source
    region = place_in_frame(source, common_look(film)) if encoded_all else None
    pictures = _small_pictures(result, position / fps, count, fps, region)
    originals = _small_pictures(source, run_of_pieces.start + (offset - 1) / fps, count + 2, fps)
    foreign = shifted = 0
    for number, picture in pictures.items():
        place = offset + number                         # in the run
        if not run_of_pieces.picture_fade_in <= place < run_of_pieces.count - run_of_pieces.picture_fade_out:
            continue                                    # a fade changes the picture on purpose
        differences = {near: float(np.abs(picture - originals[number + 1 + near]).mean())
                       for near in (-1, 0, 1) if number + 1 + near in originals}
        best = min(differences.values(), default=OTHER_PICTURE + 1)         # nothing to compare: also a fault
        foreign += best > OTHER_PICTURE
        shifted += differences.get(0, best) > best + 1
    # A change of the frame rate moves frames by up to half a place, so some neighbours are no fault then
    allowed = max(2, count // 10) if encoded_all else 0
    if foreign or (shifted > allowed and source.fps == film.fps):
        return f"{foreign + shifted} of {count} encoded frames show another picture than the source"
    return ""


# ---------------------------------------------------------------- all joins

def check_joins(film: Film, parts: list[Part], encoded_all: bool, result: Source) -> list[str]:
    """Look at the picture around every join."""
    problems, windows, expected = [], _windows(film, parts), np.unique(expected_frames(parts))
    with_hardware = _hardware_works(result.path)
    for start, end in windows:
        found = []
        originals: dict[int, str] = {}                  # frame of the result -> checksum in the source
        for part, stretch, position, offset, count in _inside(parts, start, end):
            if part.copied:
                first = stretch.run.source.frame(stretch.run.start) + offset
                sums, _ = _checksums(stretch.run.source, first, count)
                originals |= {position + frame - first: checksum for frame, checksum in sums.items()}
            else:
                found.append(_compare_encoded(film, stretch, position, offset, count, result, encoded_all))
        for hardware in (False, True) if with_hardware else (False,):
            found += _compare_copied(result, start, end, originals, expected, hardware)
        place = f"{clock(start / float(film.fps), 2)}–{clock(end / float(film.fps), 2)}"
        problems += [f"{place}: {problem}" for problem in found if problem]
    decoders = "the processor and by graphics hardware" if with_hardware else "the processor"
    if windows:
        places = ", ".join(clock(start / float(film.fps), 1) for start, _ in windows[:MOST_SHOWN])
        more = f" and {len(windows) - MOST_SHOWN} more" if len(windows) > MOST_SHOWN else ""
        print(f"pictures compared with the sources around {places}{more}: decoded by {decoders}, "
              f"{len(problems)} problems")
    return problems
