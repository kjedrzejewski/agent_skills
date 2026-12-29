"""look.py -- how a picture is stored, and whether sources can be joined as they are.

  obstacles(film)                  reasons why the picture cannot be copied, in plain words
  look_of(source)                  codec, size, colours… of a source; joins get exactly the same
  common_look(film)                what everything is converted to when the whole picture is encoded
  place_in_frame(source, look)     where a picture of another shape lies in the common one
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from common.media import clock, picture_shape, turn_of
from common.system import fail

from .film import Film, Piece, Source
from .packets import UNITS, read_packets

NAMES = {"h264": "H.264", "hevc": "HEVC"}
UNKNOWN = {None, "", "unknown", "unspecified", "reserved"}
HDR_CURVES = {"smpte2084", "arib-std-b67"}      # brightness in HDR10 and Dolby Vision, and in HLG
LOST_FRAMES = 0.001                             # a steady film may lack this part of its frames, not more


@dataclass(frozen=True)
class Look:
    """Everything a decoder has to know in advance about the picture."""
    codec: str
    width: int
    height: int
    pixel_shape: str            # "1:1" for square pixels
    pix_fmt: str                # "yuv420p10le" and the like: sampling of colours and number of bits
    range: str = ""             # the next five are empty when the file does not state them
    space: str = ""
    transfer: str = ""
    primaries: str = ""
    chroma: str = ""
    profile: str = ""
    level: int = 0
    reordering: int = 2         # how many pictures may wait for a later one (0 = no B-frames)

    @property
    def bits(self) -> int:
        return 10 if "10" in self.pix_fmt else 12 if "12" in self.pix_fmt else 8

    @property
    def full_range(self) -> bool:
        return self.range == "pc" or self.pix_fmt.startswith("yuvj")


def look_of(source: Source) -> Look:
    stream = source.stream

    def known(name: str) -> str:
        return "" if stream.get(name) in UNKNOWN else stream[name]

    shape = stream.get("sample_aspect_ratio")
    shape = "1:1" if shape in (None, "0:1", "N/A") else shape
    return Look(codec=source.video.codec, width=source.video.width, height=source.video.height,
                pixel_shape=shape, pix_fmt=source.video.pix_fmt,
                range=known("color_range"), space=known("color_space"), transfer=known("color_transfer"),
                primaries=known("color_primaries"), chroma=known("chroma_location"), profile=known("profile"),
                level=max(0, int(stream.get("level") or 0)), reordering=int(stream.get("has_b_frames") or 0))


# ---------------------------------------------------------------- can the picture be copied?

def interlaced(source: Source) -> bool:
    return source.stream.get("field_order", "progressive") not in ("progressive", "unknown")


def _differences(look: Look, first: Look) -> list[str]:
    """What a decoder could not follow in the middle of a film."""
    pairs = [("codec", NAMES.get(look.codec, look.codec), NAMES.get(first.codec, first.codec)),
             ("size", f"{look.width}x{look.height}", f"{first.width}x{first.height}"),
             ("pixel shape", look.pixel_shape, first.pixel_shape),
             ("pixel format", look.pix_fmt, first.pix_fmt)]
    for name in ("range", "space", "transfer", "primaries"):
        mine, other = getattr(look, name), getattr(first, name)
        if mine and other:                              # many files do not say; then they are taken as equal
            pairs.append((f"colour {name}", mine, other))
    return [f"{name} {mine} instead of {other}" for name, mine, other in pairs if mine != other]


def _uneven(run: Piece) -> str:
    """Description of an uneven rhythm of frames, or an empty text."""
    packets = read_packets(run.source, run.start, run.end)
    first, end = run.source.frame(run.start), run.source.frame(run.end)
    inside = (packets.frame >= first) & (packets.frame < end)
    gaps = np.setdiff1d(np.arange(first, end), packets.frame[inside])
    shaky = np.count_nonzero(packets.off_grid[inside] > 0.25)
    if len(gaps) + shaky <= max(3, (end - first) * LOST_FRAMES):
        return ""
    place = f" (the first one at {clock(run.source.time(int(gaps[0])), 2)})" if len(gaps) else ""
    return (f"variable frame rate: of {end - first} frames in an even rhythm {len(gaps)} are missing{place} "
            f"and {shaky} come too early or too late")


def obstacles(film: Film) -> list[str]:
    """Why the picture cannot be copied; an empty list when it can."""
    reasons = []
    first = film.pieces[0].source
    for source in film.sources.values():
        found = []
        if source.video.codec not in UNITS:
            found.append(f"codec {source.video.codec}; joins can be encoded only in H.264 and HEVC")
        if interlaced(source):
            found.append("interlaced picture (two half-pictures in every frame)")
        if turn_of(source.stream):
            found.append("stored rotated, as phones do")
        if source is not first:
            found += _differences(look_of(source), look_of(first))
            if source.fps != first.fps:
                found.append(f"{float(source.fps):.3f} frames per second instead of {float(first.fps):.3f}")
        if source.video.codec in UNITS:
            found += filter(None, (_uneven(run) for run in film.runs if run.source is source))
        reasons += [f"{source.path.name}: {reason}" for reason in found]
    return reasons


# ---------------------------------------------------------------- one look for everything (--reencode)

def shown_size(source: Source) -> tuple[float, float]:
    """Width and height as seen on the screen: square pixels, upright."""
    shape = picture_shape(source.path)
    return shape.width * shape.pixel, float(shape.height)


def _even(value: float) -> int:
    """The codecs store colours for blocks of 2 × 2 pixels, so sizes have to be even."""
    return max(2, round(value / 2) * 2)


def common_look(film: Film) -> Look:
    """The look of the first source, with square pixels; its codec too, when joins can be encoded in it."""
    first = film.pieces[0].source
    look = look_of(first)
    curves = {look_of(source).transfer in HDR_CURVES for source in film.sources.values()}
    if len(curves) > 1:
        fail("Some sources are HDR and some are not. Convert one kind first (\"tone mapping\").")
    width, height = map(_even, shown_size(first))
    codec = look.codec if look.codec in UNITS else ("hevc" if look.bits > 8 else "h264")
    return replace(look, codec=codec, width=width, height=height, pixel_shape="1:1", profile="", level=0,
                   pix_fmt="yuv420p10le" if look.bits > 8 else "yuv420p", reordering=2,
                   range="pc" if look.full_range else look.range)


def place_in_frame(source: Source, look: Look) -> tuple[int, int, int, int]:
    """Where the picture of a source lies in the common frame: x, y, width, height; the rest stays black."""
    width, height = shown_size(source)
    scale = min(look.width / width, look.height / height)
    inner_width, inner_height = _even(width * scale), _even(height * scale)
    if look.width - inner_width <= 4 and look.height - inner_height <= 4:       # rounding, not a border
        inner_width, inner_height = look.width, look.height
    x, y = (look.width - inner_width) // 4 * 2, (look.height - inner_height) // 4 * 2
    return x, y, inner_width, inner_height
