"""sound.py -- the sound of the result: cut to the sample, with soft edges, every track on its own.

  make_sound(film, work)            one file per track; a finished one is kept from an earlier run
  segments(film, track, form)       which samples of which source sound when
  TrackReader(path, stream, form)   samples of a track, counted from the start of the file

Sound has to be encoded again: compressed sound consists of blocks of 20 to 30 ms, and a cut rarely falls
between two of them. Lossless tracks stay lossless (FLAC), all others become AAC at a high bit rate.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Iterator

import numpy as np

from common.media import tool
from common.system import Progress, fail
from common.tracks import find_stream

from .film import Film, Track

CLICK_GUARD = 0.010             # seconds; the shortest fade at a cut that prevents a click
BLOCK = 10                      # seconds of sound kept in memory at a time
LAYOUTS = {1: "mono", 2: "stereo", 6: "5.1", 8: "7.1"}              # number of channels -> usual arrangement
AAC_KBIT = {"mono": 160, "stereo": 256, "5.1": 512, "7.1": 640}     # at these rates no loss can be heard
RATES = {32000, 44100, 48000, 88200, 96000}
LOSSLESS = ("flac", "alac", "pcm_", "truehd", "mlp", "wavpack", "tta")


@dataclass(frozen=True)
class SoundForm:
    """Form of the samples of one track of the result."""
    rate: int
    layout: str
    lossless: bool
    bits: int                   # per sample, of a lossless track

    @property
    def channels(self) -> int:
        return next(count for count, name in LAYOUTS.items() if name == self.layout)

    def encoder(self) -> list:
        """Arguments of ffmpeg."""
        if not self.lossless:
            return ["-c:a", "aac", "-b:a", f"{AAC_KBIT[self.layout]}k"]
        if self.bits <= 16:
            return ["-c:a", "flac", "-sample_fmt", "s16"]
        return ["-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", 24]


def sound_form(track: Track) -> SoundForm:
    """A form that all sources of the track fit into: their common rate and the most channels."""
    found = [find_stream(path, stream, "audio") for path, stream in track.inputs.values()]
    rates = {int(stream["sample_rate"]) for stream in found}
    channels = max(int(stream["channels"]) for stream in found)
    bits = max(int(stream.get("bits_per_raw_sample") or stream.get("bits_per_sample") or 16)
               for stream in found)
    return SoundForm(rate=rates.pop() if len(rates) == 1 and rates <= RATES else 48000,
                     layout=LAYOUTS[min((count for count in LAYOUTS if count >= channels), default=8)],
                     lossless=all(stream["codec_name"].startswith(LOSSLESS) for stream in found), bits=bits)


# ---------------------------------------------------------------- reading

def _message(messages: IO[bytes]) -> str:
    messages.seek(0)
    return messages.read().decode("utf-8", "replace").strip()[-1500:]


class TrackReader:
    """Reads a track from the start of the file onwards. Sample 0 is the moment 0:00, also when the track
    begins later. Reading all that comes before a cut costs seconds, but the count of samples is exact: after
    a seek it may be wrong by a millisecond, because MKV rounds its time stamps."""

    def __init__(self, path: Path, stream: str, form: SoundForm):
        self.origin = (path, stream, form)
        self.channels = form.channels
        self.position = 0                               # the next sample to be read
        self.messages = tempfile.TemporaryFile()
        shape = f"sample_fmts=flt:sample_rates={form.rate}:channel_layouts={form.layout}"
        self.process = subprocess.Popen(
            [tool("ffmpeg"), "-v", "error", "-nostdin", "-i", str(path), "-map", stream,
             "-af", f"aresample=async=1:first_pts=0,aformat={shape}", "-f", "f32le", "-"],
            stdout=subprocess.PIPE, stderr=self.messages)

    def _next(self, count: int) -> np.ndarray:
        """Up to `count` samples in rows of channels; fewer at the end of the track."""
        row = 4 * self.channels                         # bytes
        data = self.process.stdout.read(count * row)
        if len(data) < count * row and self.process.wait():
            fail(f"Reading the sound of {self.origin[0].name} failed:\n{_message(self.messages)}")
        return np.frombuffer(data[:len(data) // row * row], "<f4").reshape(-1, self.channels)

    def read(self, first: int, count: int) -> np.ndarray:
        """`count` samples from `first` on, in rows of channels; silence after the end of the track."""
        if first < self.position:
            raise ValueError("a track can only be read forwards")
        while self.position < first:
            step = min(first - self.position, 1 << 20)
            self._next(step)
            self.position += step
        found = self._next(count)
        self.position += count
        return np.pad(found, ((0, count - len(found)), (0, 0)))

    def close(self) -> None:
        self.process.kill()
        self.process.stdout.close()
        self.process.wait()
        self.messages.close()


class Readers:
    """Lends readers. One that stands before the wanted place goes on, instead of a new one starting anew."""

    def __init__(self) -> None:
        self.opened: list[TrackReader] = []
        self.free: list[TrackReader] = []

    def take(self, path: Path, stream: str, form: SoundForm, first: int) -> TrackReader:
        """A reader that can go on to the sample `first`."""
        fitting = [reader for reader in self.free
                   if reader.origin == (path, stream, form) and reader.position <= first]
        if not fitting:
            self.opened.append(TrackReader(path, stream, form))
            return self.opened[-1]
        nearest = max(fitting, key=lambda reader: reader.position)
        self.free.remove(nearest)
        return nearest

    def give_back(self, reader: TrackReader) -> None:
        self.free.append(reader)

    def close(self) -> None:
        for reader in self.opened:
            reader.close()


# ---------------------------------------------------------------- cutting and mixing

@dataclass
class Segment:
    """The sound of one run of pieces. All numbers are samples."""
    path: Path
    stream: str
    first: int                  # in the source
    position: int               # in the result
    count: int
    fade_in: int
    fade_out: int
    reader: TrackReader | None = None

    def volume(self, start: int, count: int) -> np.ndarray:
        """Volume of `count` samples from `start` on: a smooth curve at both ends, 1 between them."""
        place = np.arange(start, start + count) + 0.5
        volume = np.ones(count)
        for distance, length in ((place, self.fade_in), (self.count - place, self.fade_out)):
            if length:
                volume *= 0.5 - 0.5 * np.cos(np.pi * np.clip(distance / length, 0, 1))
        return volume.astype(np.float32)


def segments(film: Film, track: Track, form: SoundForm) -> list[Segment]:
    """What sounds when. Sound that would begin before the result or go on after it is cut there."""
    total, found = round(film.seconds * form.rate), []
    for run in film.runs:
        if run.source.name not in track.inputs:
            continue
        first, end = round(run.sound_start * form.rate), round(run.sound_end * form.rate)
        position = round(run.in_result(run.sound_start) * form.rate)
        early = max(0, -position)
        count = min(end - first, total - position) - early
        if count > 0:
            fade_in, fade_out = (min(round((CLICK_GUARD if fade is None else fade) * form.rate), count // 2)
                                 for fade in (run.fade_in, run.fade_out))
            found.append(Segment(*track.inputs[run.source.name], first + early, position + early, count,
                                 fade_in, fade_out))
    return found


def _mixed(film: Film, track: Track, form: SoundForm) -> Iterator[np.ndarray]:
    """The whole track, block after block. Segments overlap where sound reaches into a neighbouring piece."""
    total, step = round(film.seconds * form.rate), BLOCK * form.rate
    readers, waiting = Readers(), segments(film, track, form)
    try:
        for begin in range(0, total, step):
            block = np.zeros((min(step, total - begin), form.channels), np.float32)
            for segment in list(waiting):
                start = max(0, begin - segment.position)            # the part of the segment in this block
                end = min(segment.count, begin + len(block) - segment.position)
                if end <= start:
                    continue
                if segment.reader is None:
                    segment.reader = readers.take(segment.path, segment.stream, form, segment.first)
                samples = segment.reader.read(segment.first + start, end - start)
                place = segment.position + start - begin
                block[place:place + end - start] += samples * segment.volume(start, end - start)[:, None]
                if end == segment.count:
                    readers.give_back(segment.reader)
                    waiting.remove(segment)
            yield block
    finally:
        readers.close()


# ---------------------------------------------------------------- the finished tracks

def _file_name(film: Film, track: Track, form: SoundForm) -> str:
    """A name made of everything that decides about the content: an existing file is always the right one."""
    facts: list = [film.seconds, str(form), *map(str, form.encoder())]
    for segment in segments(film, track, form):
        file = segment.path.stat()
        facts.append([segment.path.name, file.st_size, file.st_mtime_ns, segment.stream, segment.first,
                      segment.position, segment.count, segment.fade_in, segment.fade_out])
    return f"sound_{hashlib.sha1(json.dumps(facts).encode()).hexdigest()[:12]}.mka"


def _write(film: Film, track: Track, form: SoundForm, file: Path, progress: Progress, done: float) -> None:
    """Mix a track and encode it at the same time, so that it never has to be stored uncompressed."""
    command = [tool("ffmpeg"), "-v", "error", "-y", "-f", "f32le", "-ar", form.rate,
               "-channel_layout", form.layout, "-i", "-", *form.encoder(), file]
    with tempfile.TemporaryFile() as messages:
        encoder = subprocess.Popen([*map(str, command)], stdin=subprocess.PIPE, stderr=messages)
        try:
            for number, block in enumerate(_mixed(film, track, form)):
                encoder.stdin.write(block.tobytes())
                progress.update(done + number * BLOCK)
            encoder.stdin.close()
        except BrokenPipeError:                         # the encoder gave up; its message follows
            pass
        except BaseException:
            encoder.kill()
            raise
        if encoder.wait():
            fail(f"Encoding the sound failed:\n{_message(messages)}")


def make_sound(film: Film, work: Path) -> list[Path]:
    """Create the missing sound files; returns the files of all tracks in order."""
    forms = [sound_form(track) for track in film.audio]
    files = [work / _file_name(film, track, form) for track, form in zip(film.audio, forms)]
    missing = [file for file in files if not file.exists()]
    progress = Progress("  sound", film.seconds * len(missing))
    for number, (track, form, file) in enumerate(zip(film.audio, forms, files), 1):
        name = f"sound {number}/{len(files)}: {track.title or track.language or 'track'}"
        if file not in missing:
            print(f"{name}: ready")
            continue
        silent = [source for source in film.sources if source not in track.inputs]
        print(f"{name}, {form.layout}, {form.rate} Hz, {'FLAC' if form.lossless else 'AAC'}"
              + (f"; silence during: {', '.join(silent)}" if silent else ""))
        unfinished = file.with_suffix(".part.mka")
        _write(film, track, form, unfinished, progress, missing.index(file) * film.seconds)
        os.replace(unfinished, file)
    return files
