"""parts.py -- the plan of the picture: which frames are copied and which have to be encoded.

  plan_parts(film, encode_all)      the whole picture of the result as a chain of parts

A copied part begins at a keyframe and ends where no copied frame needs a later one (packets.copy_range).
What is left between two copied parts -- the end of one piece, black, the beginning of the next -- is encoded
as one part, so that the encoder sees it as one stretch of film.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterator

import numpy as np

from .film import Film, Piece, Source
from .packets import copy_range, read_packets

LONGEST_ENCODED = 60            # seconds; more goes into several files, so an interruption costs little


@dataclass(eq=False)
class Stretch:
    """Consecutive frames of a run of pieces, or black when `run` is None."""
    run: Piece | None
    offset: int                 # frames from the beginning of the run
    count: int
    beside: tuple[tuple[Source, float], ...] = ()       # black: the frames before and after it (source, time)


@dataclass(eq=False)
class Part:
    """A part of the picture kept in one file."""
    copied: bool
    position: int                       # its first frame in the result
    stretches: list[Stretch] = field(default_factory=list)
    file: Path | None = None
    # known in advance for copied parts only
    order: np.ndarray | None = None     # frames in file order, 0 = the first one of the part
    data: np.ndarray | None = None      # checksums of the picture data in the source, in the same order
    size: int = 0                       # bytes
    own_settings: bool = False          # every keyframe brings its own settings of the decoder
    restarts: bool = False              # its pictures are numbered from 0 on

    @property
    def count(self) -> int:
        """Length in frames."""
        return sum(stretch.count for stretch in self.stretches)


def _copied_part(run: Piece, spare: int = 0) -> Part | None:
    """The longest part of a run that can be copied. Frames of a fade change, so they are encoded; `spare`
    frames at the end are left to be encoded in any case."""
    packets = read_packets(run.source, run.start, run.end)
    first = run.source.frame(run.start)
    a, b = copy_range(packets, first + run.picture_fade_in, first + run.count - run.picture_fade_out - spare)
    if a == b:
        return None
    inside = (packets.frame >= a) & (packets.frame < b)
    part = Part(True, run.position + a - first, [Stretch(run, a - first, b - a)])
    part.order = packets.frame[inside] - a
    part.data = packets.data[inside]
    part.size = int(packets.size[inside].sum())
    part.own_settings = bool(packets.settings[inside & packets.entry].all())
    part.restarts = bool(packets.restart[inside][0])
    return part


def _copied_parts(film: Film) -> list[Part | None]:
    """What can be copied from each run.

    Decoders put pictures in order by their numbers, and HEVC films often go on counting through keyframes.
    So where one copied part follows another, the numbers may fall back, and some players then never show the
    last pictures of the first part. A few encoded frames in between start the count anew."""
    copied = [_copied_part(run) for run in film.runs]
    for number, (before, after) in enumerate(zip(copied, copied[1:])):
        if before and after and before.position + before.count == after.position and not after.restarts:
            copied[number] = _copied_part(film.runs[number], spare=1)
    return copied


def _encoded_parts(stretches: list[Stretch], position: int, longest: int) -> Iterator[Part]:
    """Neighbouring stretches in one part, or in several when they are very long."""
    part = Part(False, position)
    for stretch in stretches:
        used = 0
        while used < stretch.count:
            if part.count == longest:
                yield part
                part = Part(False, part.position + longest)
            taken = min(stretch.count - used, longest - part.count)
            part.stretches.append(replace(stretch, offset=stretch.offset + used, count=taken))
            used += taken
    if part.stretches:
        yield part


def plan_parts(film: Film, encode_all: bool) -> list[Part]:
    """The whole picture, part after part."""
    longest = round(LONGEST_ENCODED * film.fps)
    parts: list[Part] = []
    waiting: list[Stretch] = []         # to be encoded together, up to the next copied part
    waiting_from = 0                    # frame of the result where they begin
    last_frame: tuple = ()              # (source, time) of the last frame of the previous run
    copied_parts = [None] * len(film.runs) if encode_all else _copied_parts(film)
    for run, copied in zip(film.runs, copied_parts):
        waiting.append(Stretch(None, 0, run.black, beside=(*last_frame, (run.source, run.start))))
        last_frame = ((run.source, run.end - 1 / float(film.fps)),)
        done = 0                        # frames of this run that already have their place
        if copied:
            done = copied.stretches[0].offset
            waiting.append(Stretch(run, 0, done))
            parts += [*_encoded_parts(waiting, waiting_from, longest), copied]
            done += copied.count
            waiting, waiting_from = [], run.position + done
        waiting.append(Stretch(run, done, run.count - done))
    return parts + list(_encoded_parts(waiting, waiting_from, longest))
