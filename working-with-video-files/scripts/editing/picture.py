"""picture.py -- the files of the picture: copied parts cut out to the packet, encoded ones made to match.

  make_parts(parts, film, work, encode_all)     create what is missing in the work folder

Files are named after everything that decides about their content. So an existing file is always the right
one, interrupted work goes on where it stopped, and a changed list redoes only what has changed.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

import numpy as np

from common.media import run
from common.results import run_ffmpeg
from common.system import Progress, fail

from .encoding import encode_part, encoder
from .film import Film, Source
from .look import Look, common_look, look_of
from .packets import frames_in
from .parts import Part

CRA, BLA = 21, 18               # two types of HEVC keyframes, see _mark_splice
RECIPE = 1                      # to be raised when parts are made in a new way: then old files are not reused


# ---------------------------------------------------------------- copying

def _mark_splice(file: Path) -> None:
    """Tell HEVC decoders that the first picture of the file does not follow the ones shown before it.

    Many HEVC films begin their groups with a CRA picture, whose number continues the previous group. After a
    cut that numbering is broken, and a decoder shows the new picture before the last ones of the old part.
    The standard has a separate type for this place, BLA ("broken link"), which differs only in its number."""
    packet = run(["ffmpeg", "-v", "error", "-nostdin", "-i", file, "-map", "0:v:0", "-c", "copy",
                  "-frames:v", "1", "-f", "data", "-"]).stdout
    with open(file, "r+b") as stream:
        begin = stream.read(len(packet) + (1 << 20)).find(packet)
        if begin < 0:
            fail(f"{file.name}: the first picture was not found in the file")
        place = 0
        while place < len(packet):                      # units: 4 bytes of length, then the unit itself
            length = int.from_bytes(packet[place:place + 4], "big")
            header = packet[place + 4]                  # 1 bit, 6 bits of type, 1 bit
            if header >> 1 & 0b111111 == CRA:
                stream.seek(begin + place + 4)
                stream.write(bytes([header & 0b10000001 | BLA << 1]))
            place += 4 + length


def _settings_filter(part: Part) -> str:
    """A filter that puts the settings of the decoder in front of every keyframe. Parts of the result differ
    in them, and after a jump in the player only what stands at the keyframe itself is sure to be right.

    Keyframes that bring their own are left alone: for HEVC the filter would add the common settings of the
    file as well, and a decoder that sees them change forgets the pictures that the next ones refer to."""
    codec = part.stretches[0].run.source.video.codec
    return "" if codec == "hevc" and part.own_settings else f",{codec}_mp4toannexb"


def _copy_part(part: Part, film: Film, file: Path, progress: Progress, done: int) -> None:
    """Copy exactly the wanted packets and give them times from 0 on. Seeking alone goes back to an earlier
    keyframe, so a filter drops everything outside the part. Decoding times are counted from far below, as in
    packets.py; the real ones are set when the parts are joined."""
    run_of_pieces, offset = part.stretches[0].run, part.stretches[0].offset
    source, frame = run_of_pieces.source, 1 / float(film.fps)
    begin = run_of_pieces.start + offset * frame
    zero = source.zero + begin                          # time stamp of the first copied frame in the source
    before, after = zero - frame / 2, zero + (part.count - 0.5) * frame
    number = f"round((PTS*TB-{zero:.6f})*{film.fps})"
    filters = (f"noise=drop='lt(pts*tb,{before:.6f})+gte(pts*tb,{after:.6f})',"
               f"setts=pts='round({number}/({film.fps})/TB)':dts='N-1000000'{_settings_filter(part)}")
    margin = 2.0
    while True:
        start = max(0.0, begin - margin)
        seek = ["-ss", f"{start:.6f}"] if start > 0 else []
        length = begin - start + part.count * frame + 2
        run_ffmpeg([*seek, "-t", f"{length:.6f}", "-copyts", "-i", source.path, "-map",
                    f"0:{source.video.index}", "-c", "copy", "-bsf:v", filters, "-map_metadata", -1,
                    "-write_crc32", 0,                  # no checksums, because _mark_splice changes a byte
                    file], progress, done)
        if np.array_equal(frames_in(file, film.fps), part.order):
            break
        if start == 0:
            fail(f"{source.path.name}: copying from {begin:.3f} s gave other frames than expected")
        margin *= 8                                     # some formats start reading after the wanted place
    if source.video.codec == "hevc":
        _mark_splice(file)


# ---------------------------------------------------------------- all parts

def _file_name(part: Part, film: Film, look: Look, encode_all: bool) -> str:
    def moment(source: Source, time: float) -> list:
        file = source.path.stat()
        return [source.path.name, file.st_size, file.st_mtime_ns, round(time, 4)]

    facts: list = [RECIPE, str(film.fps)]
    for stretch in part.stretches:
        if stretch.run is None:
            facts.append([stretch.count, *(moment(*frame) for frame in stretch.beside)])
        else:
            facts.append([*moment(stretch.run.source, stretch.run.start), stretch.offset, stretch.count])
        if stretch.run and not part.copied:
            facts.append([stretch.run.count, stretch.run.picture_fade_in, stretch.run.picture_fade_out])
    if not part.copied:
        facts += [str(look), *map(str, encoder(look, film.fps, encode_all))]
    digest = hashlib.sha1(json.dumps(facts).encode()).hexdigest()[:12]
    return f"{'copied' if part.copied else 'encoded'}_{digest}.mkv"


def _check_space(parts: list[Part], work: Path) -> None:
    needed = 2 * sum(part.size for part in parts if not part.file.exists())     # the parts and the result
    free = shutil.disk_usage(work).free
    if free < needed:
        fail(f"Too little space in {work}: {free / 1e9:.1f} GB free, about {needed / 1e9:.1f} GB needed.\n"
             f"Choose a folder on another disk with --work.")


def make_parts(parts: list[Part], film: Film, work: Path, encode_all: bool) -> None:
    """Create the missing files of all parts, copied ones first."""
    look = common_look(film) if encode_all else look_of(film.pieces[0].source)
    for part in parts:
        part.file = work / _file_name(part, film, look, encode_all)
    _check_space(parts, work)
    for copied, action in ((True, "copying"), (False, "encoding")):
        chosen = [part for part in parts if part.copied == copied]
        missing = [part for part in chosen if not part.file.exists()]
        if not chosen:
            continue
        ready = f"; {len(chosen) - len(missing)} parts ready" if len(missing) < len(chosen) else ""
        print(f"picture, {action}: {len(chosen)} parts, {sum(part.count for part in chosen)} frames{ready}")
        progress, done = Progress(f"  {action}", sum(part.count for part in missing)), 0
        for part in missing:
            unfinished = part.file.with_suffix(".part.mkv")
            if copied:
                _copy_part(part, film, unfinished, progress, done)
            else:
                encode_part(part, film, look, encode_all, unfinished, progress, done)
            os.replace(unfinished, part.file)
            done += part.count
