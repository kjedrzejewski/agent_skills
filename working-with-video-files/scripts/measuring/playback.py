"""playback.py -- what a player really shows and plays: VLC plays a stretch of a film without a window.

  play(film, start, seconds, …)          -> Played: the pictures and the sound that came out
  silences(played, film, track, start)   where the player was silent although the track has sound
  Overlay(played, film, start)           what the player has drawn into the picture: .appeared_at(moment)

Everything else that looks into a film reads the whole of it and finds what lies in the wrong place as well. A
player reads on only as fast as it plays, so it alone shows what a viewer misses."""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from common.media import audio, frames, tool, video_info
from common.requirements import vlc
from common.system import fail

WIDTH = 480                 # px of the pictures that are compared
RATE = 8000                 # samples per second of the sound that is compared
LEAD = 2.0                  # s; the player may begin so much earlier or later than it was told to
PATIENCE = 60.0             # s longer than the stretch itself, for starting and ending the player
SLOW = 1300                 # ms; a player that has to look farther ahead than this could not keep up...
ENOUGH = 0.9                # ...nor could one that has shown less than this part of the pictures

GROUP = 1.0                 # s of pictures that are matched with the film together
THINNED = 4                 # every so-many-th pixel is enough for that
CLEARLY = 1.0               # mean difference of brightness (0 to 255) by which another match has to be better;
                            # in a picture that hardly moves, the neighbours fit as well as the right one
LARGE = 60                  # larger differences come from texts and count no more than this
SAME_PICTURE = 8.0          # difference of brightness of most pixels in two copies of one picture
DRAWN = 25                  # a pixel that differs by more belongs to something the player has drawn
ANOTHER = 60                # such a pixel belongs to another text when its brightness has changed by more
BLOCK = 10                  # px; the picture is judged in squares of this size, about a letter
FEW_PIXELS = 8              # fewer drawn ones in a square are no piece of a letter
MOSTLY = 0.5                # part of them that has to be new; at the edges of a letter that stays, some are, too
LETTERS = 2                 # so many squares with something new are a text
BEFORE, AFTER = 0.1, 0.6    # s; a text is looked for between these moments around its beginning

WINDOW = 0.02               # s of sound measured at once
QUIET = 0.003               # loudness (0 to 1) below which nothing is heard
LOST = 0.25                 # sound that comes out with less than this part of its loudness is missing
SHORTEST_LOSS = 0.5         # s


@dataclass
class Played:
    """What came out of the player."""
    seconds: float
    pictures: np.ndarray        # picture × height × width, gray
    sound: np.ndarray           # samples, RATE per second
    kept_up: bool               # False: the computer was too slow, so nothing can be said


# ---------------------------------------------------------------- playing

def _size(film: Path) -> tuple[int, int]:
    info = video_info(film)
    return WIDTH, max(2, round(WIDTH * info.height / info.width / 2) * 2)


def play(film: Path, start: float, seconds: float, sound_track: int | None = None,
         subtitle_track: int | None = None) -> Played:
    """Play a stretch at normal speed. Without numbers of tracks (0 = the first one) the player chooses them, as
    it does when somebody opens the film."""
    width, height = _size(film)
    with tempfile.TemporaryDirectory(prefix="playback-") as name:
        picture, sound, log = (Path(name) / file for file in ("picture.y4m", "sound.wav", "log.txt"))
        tracks = [f"--{kind}-track={number}" for kind, number in (("audio", sound_track), ("sub", subtitle_track))
                  if number is not None]
        # Decoded by the processor, because otherwise this kind of output has no subtitles.
        player = [vlc(), "-vv", "-I", "dummy", "--ignore-config", "--no-media-library", "--no-video-title-show",
                  "--no-sub-autodetect-file", "--aout=afile", f"--audiofile-file={sound}", "--codec=avcodec,any",
                  "--avcodec-hw=none", "--vout=yuv", "--yuv-chroma=I420", "--yuv-yuv4mpeg2", f"--yuv-file={picture}",
                  *tracks, f"--start-time={start:.2f}", f"--run-time={seconds:.2f}", str(film), "vlc://quit"]
        reader = [tool("ffmpeg"), "-v", "error", "-nostdin", "-f", "yuv4mpegpipe", "-i", str(picture),
                  "-vf", f"scale={width}:{height}:flags=area,format=gray", "-f", "rawvideo", "-"]
        raw = _run_both(player, reader, picture, log, seconds)
        text = log.read_text(encoding="utf-8", errors="replace")
        heard = audio(sound, rate=RATE) if sound.is_file() and sound.stat().st_size > 1000 else np.zeros(0, np.float32)
    count = len(raw) // (width * height)
    if not count:
        fail(f"VLC played nothing of {film.name}. The end of its messages:\n{text[-800:]}")
    delays = [int(number) for number in re.findall(r"pts_delay increased to (\d+) ms", text)]
    in_time = max(delays, default=0) <= SLOW and count >= ENOUGH * seconds * float(video_info(film).fps)
    return Played(seconds, np.frombuffer(raw, np.uint8)[:count * width * height].reshape(count, height, width),
                  heard, in_time)


def _run_both(player: list[str], reader: list[str], picture: Path, log: Path, seconds: float) -> bytes:
    """The player writes its pictures into a pipe, and ffmpeg makes them small. Where there are no pipes with
    names (Windows), they go through a large file."""
    has_pipes, result = hasattr(os, "mkfifo"), []

    def read() -> None:
        result.append(subprocess.run(reader, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout)

    if has_pipes:
        os.mkfifo(picture)
        reading = threading.Thread(target=read, daemon=True)
        reading.start()
    with open(log, "wb") as messages:
        try:
            subprocess.run(player, stdin=subprocess.DEVNULL, stdout=messages, stderr=messages,
                           timeout=seconds + PATIENCE)
        except subprocess.TimeoutExpired:
            pass                                            # what has been played until now is judged
    if not has_pipes:
        read()
    elif reading.is_alive():
        _end_pipe(picture)
        reading.join(PATIENCE)
    return result[0] if result else b""


def _end_pipe(picture: Path) -> None:
    """If the player never opened the pipe, ffmpeg would wait for it for ever."""
    try:
        os.close(os.open(picture, os.O_WRONLY | os.O_NONBLOCK))
    except OSError:
        pass                                                # ffmpeg has closed it already


# ---------------------------------------------------------------- the picture

class Overlay:
    """What the player has drawn into the picture: the difference from the same pictures of the film."""

    def __init__(self, played: Played, film: Path, start: float):
        self.pictures = played.pictures.astype(np.int16)
        end = start + played.seconds + LEAD
        found = list(frames(film, max(0.0, start - LEAD), end, size=_size(film), pix_fmt="gray"))
        self.film = np.array([picture for _, picture in found], np.int16)
        self.times = np.array([time for time, _ in found])
        self.partner = self._partners(max(1, round(GROUP * float(video_info(film).fps))), start)

    def _partners(self, group: int, start: float) -> np.ndarray:
        """Number of the picture of the film that belongs to each picture played. The player may begin earlier or
        later and drop pictures, so this is checked anew every second."""
        thin, film = (pictures[:, ::THINNED, ::THINNED] for pictures in (self.pictures, self.film))
        partner = np.zeros(len(thin), int)

        def difference(some: np.ndarray, shift: int) -> float:
            inside = some[(some + shift >= 0) & (some + shift < len(film))]
            if len(inside) < max(1, len(some) // 2):
                return float("inf")
            return float(np.minimum(np.abs(thin[inside] - film[inside + shift]), LARGE).mean())

        shift = int(np.searchsorted(self.times, start))     # where the first picture is expected
        reach, better_by = max(group, 2 * shift), 0.0
        for first in range(0, len(thin), group):
            some = np.arange(first, min(first + group, len(thin)), max(1, group // 6))
            near = sorted(range(shift - reach, shift + reach + 1), key=lambda other: abs(other - shift))
            best = min(near, key=lambda other: difference(some, other))
            if difference(some, best) < difference(some, shift) - better_by:
                shift = best
            reach, better_by = group, CLEARLY
            partner[first:first + group] = np.arange(first, min(first + group, len(thin))) + shift
        return np.clip(partner, 0, len(film) - 1)

    def _drawn_at(self, moment: float) -> tuple[np.ndarray, np.ndarray] | None:
        """The picture shown at a moment, and which of its pixels the player has drawn; None if the moment was
        not played or cannot be compared."""
        number = int(np.abs(self.times[self.partner] - moment).argmin())
        picture = self.pictures[number]
        difference = np.abs(picture - self.film[self.partner[number]])
        if abs(self.times[self.partner[number]] - moment) > BEFORE or np.median(difference) > SAME_PICTURE:
            return None
        return picture, difference > DRAWN

    def new_letters(self, start: float, end: float) -> int | None:
        """How many squares of the picture show a piece of text after a moment that was not there before it."""
        before, after = self._drawn_at(start - BEFORE), self._drawn_at(min(start + AFTER, (start + end) / 2))
        if before is None or after is None:
            return None
        change = np.abs(before[0] - after[0])
        # A white letter that was over a white picture is there all the time, although it did not stand out.
        drawn = after[1] & (before[1] | (change > DRAWN))
        new = drawn & (~before[1] | (change > ANOTHER))
        drawn, new = _by_blocks(drawn), _by_blocks(new)
        return int(((drawn >= FEW_PIXELS) & (new > MOSTLY * drawn)).sum())

    def appeared_at(self, start: float, end: float) -> bool | None:
        """Whether something new was drawn when a text should begin; None if that cannot be told."""
        letters = self.new_letters(start, end)
        return None if letters is None else letters >= LETTERS


def _by_blocks(pixels: np.ndarray) -> np.ndarray:
    """Number of pixels in every square of the picture."""
    rows, columns = (size // BLOCK for size in pixels.shape)
    whole = pixels[:rows * BLOCK, :columns * BLOCK]
    return whole.reshape(rows, BLOCK, columns, BLOCK).sum((1, 3))


# ---------------------------------------------------------------- the sound

def _loudness(sound: np.ndarray) -> np.ndarray:
    step = round(WINDOW * RATE)
    count = len(sound) // step
    return np.sqrt((sound[:count * step].reshape(count, step) ** 2).mean(axis=1)) if count else np.zeros(0)


def silences(played: Played, film: Path, track: int, start: float) -> list[tuple[float, float]]:
    """Stretches in which the player was silent although the track has sound there."""
    first, end = max(0.0, start - LEAD), start + played.seconds
    heard = _loudness(played.sound)
    wanted = _loudness(audio(film, f"0:a:{track}", first, end + LEAD, rate=RATE))
    if not len(heard):
        return [(start, end)] if wanted.max(initial=0) > QUIET else []
    shifts = range(max(1, len(wanted) - len(heard) + 1))
    size = min(len(heard), len(wanted))
    shift = max(shifts, key=lambda s: _likeness(heard[:size], wanted[s:s + size]))
    wanted = wanted[shift:shift + size]
    lost, found, step = (wanted > QUIET) & (heard[:size] < LOST * wanted), [], round(SHORTEST_LOSS / WINDOW)
    for place in range(0, size - step + 1, step):
        if lost[place:place + step].mean() > 0.9:
            begin, end = (first + (shift + number) * WINDOW for number in (place, place + step))
            if found and begin - found[-1][1] < WINDOW:
                found[-1] = (found[-1][0], end)
            else:
                found.append((begin, end))
    return found


def _likeness(a: np.ndarray, b: np.ndarray) -> float:
    size = min(len(a), len(b))
    a, b = a[:size] - a[:size].mean(), b[:size] - b[:size].mean()
    return float((a * b).sum() / (np.sqrt((a ** 2).sum() * (b ** 2).sum()) + 1e-12))
