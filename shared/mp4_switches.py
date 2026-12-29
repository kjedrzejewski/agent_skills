"""mp4_switches.py -- switching subtitle tracks of an MP4 file off for good.

  switch_off(file, keep_on)      `keep_on`: for every subtitle track in order, whether it stays switched on

ffmpeg switches the first subtitle track on when none is the default one, and a player then shows it unasked.
The switch is one bit in the header of the track, so it can be changed in the finished file. An MP4 file
consists of boxes inside boxes: moov (index) > trak (track) > tkhd (header) and mdia > hdlr (kind of track).
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import BinaryIO, Iterator

SUBTITLE_KINDS = (b"sbtl", b"text", b"subt")


def _boxes(stream: BinaryIO, start: int, end: int) -> Iterator[tuple[str, int, int]]:
    """(name, start of the content, end) of the boxes in a part of the file."""
    while start + 8 <= end:
        stream.seek(start)
        size, name = struct.unpack(">I4s", stream.read(8))
        content = start + 8
        if size == 1:                                   # a large box: its size follows in 8 bytes
            size, content = struct.unpack(">Q", stream.read(8))[0], start + 16
        elif size == 0:                                 # the last box: up to the end of the file
            size = end - start
        if size < 8:
            return
        yield name.decode("latin-1"), content, start + size
        start += size


def _inside(stream: BinaryIO, box: tuple[int, int]) -> dict[str, tuple[int, int]]:
    """Name -> (start of the content, end) of the boxes directly inside a box."""
    return {name: (start, end) for name, start, end in _boxes(stream, *box)}


def _switches(stream: BinaryIO, length: int) -> list[int]:
    """Places of the bytes that hold the switches of the subtitle tracks."""
    index = _inside(stream, (0, length))["moov"]
    places = []
    for name, start, end in _boxes(stream, *index):
        if name == "trak":
            track = _inside(stream, (start, end))
            handler = _inside(stream, track["mdia"])["hdlr"][0]
            stream.seek(handler + 8)
            if stream.read(4) in SUBTITLE_KINDS:
                places.append(track["tkhd"][0] + 3)     # 1 byte of version, then 3 bytes of flags
    return places


def switch_off(file: Path, keep_on: list[bool]) -> None:
    with open(file, "r+b") as stream:
        for stays, place in zip(keep_on, _switches(stream, file.stat().st_size)):
            if not stays:
                stream.seek(place)
                flags = stream.read(1)[0]
                stream.seek(place)
                stream.write(bytes([flags & 0b11111110]))
