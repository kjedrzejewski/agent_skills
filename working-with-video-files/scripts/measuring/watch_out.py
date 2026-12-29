"""watch_out.py -- what in a file often causes trouble, and what it means in practice (used by file_info.py).

  warnings(data)     (code, explanation) for everything worth knowing in the description of one file
"""
from __future__ import annotations

import re
from typing import Iterator

from common.media import clock

from .sound import SILENT

LONG_KEYFRAME_DISTANCE = 10.5           # seconds; encoders usually leave 2 to 10 between keyframes
NOTICEABLE_SHIFT = 0.045                # seconds; one frame at 23.976 frames per second is 0.042
UNEVEN_SHARE = 0.01                     # with more uneven frames than this the frame rate is variable
LENGTH_DIFFERENCE = 1.0                 # seconds between the ends of picture and sound
NOTHING_MORE = 5.0                      # seconds without picture and sound at the end of a file
QUIET = -30.0                           # LUFS; television and streaming are at −24 to −14

Warnings = Iterator[tuple[str, str]]


def warnings(data: dict) -> Warnings:
    if "picture" in data:
        yield from frame_warnings(data["picture"])
        yield from picture_warnings(data["picture"])
    yield from timing_warnings(data)
    yield from track_warnings(data)


# ---------------------------------------------------------------- picture

def frame_warnings(picture: dict) -> Warnings:
    """How the frames follow one another."""
    usual, uneven, missing = picture["usual_step"] * 1000, picture["uneven_share"], picture["missing_times"]
    if uneven > UNEVEN_SHARE:
        yield "variable-frame-rate", (
            f"Variable frame rate: {uneven:.0%} of the frames do not last the usual {usual:.0f} ms. Count "
            f"time in seconds, not in frames; before editing, re-encode to a constant rate.")
    elif missing:
        time, step = max(missing, key=lambda hole: hole[1])
        yield "missing-frames", (
            f"Missing frames in {len(missing)} places; the longest hole lasts {step:.2f} s, at "
            f"{clock(time, 2)}. The picture stands still there.")
    if picture["repeated_times"]:
        yield "repeated-times", (
            f"{len(picture['repeated_times'])} frames have the same time as another one, first at "
            f"{clock(picture['repeated_times'][0], 2)}; typical of a file glued together from parts. Frame "
            f"numbers and times drift apart, so count time in seconds.")
    distance = picture["longest_keyframe_distance"]
    if distance > LONG_KEYFRAME_DISTANCE:
        yield "rare-keyframes", (
            f"Keyframes {distance:.0f} s apart or more: jumping to a place is slow, and a cut without "
            f"re-encoding can only begin at a keyframe.")
    if picture["scan"] == "interlaced":
        yield "interlaced", (
            "Interlaced: each frame holds two moments, which gives comb-like stripes in motion. Deinterlace "
            "(ffmpeg filter bwdif) before reading text from the picture or re-encoding.")
    if picture["scan"] == "telecined":
        yield "telecined", (
            "Telecined: a 24 frames/s film stretched to 30 by blending fields, so some frames show stripes. "
            "The ffmpeg filters fieldmatch,decimate restore the original frames.")


def picture_warnings(picture: dict) -> Warnings:
    """Colours, shape and the mark of the codec."""
    stored = f"{picture['width']}×{picture['height']}"
    shown = f"{picture['shown_width']}×{picture['shown_height']}"
    if picture["hdr"]:
        yield "hdr", (
            f"{picture['hdr']}: pictures taken from it look pale on an ordinary screen, and re-encoding must "
            f"keep the colour data or convert them.")
    if picture["bits"] > 8 and picture["codec"] == "h264":
        yield "high-bit-depth", (
            f"{picture['bits']} bits per colour in H.264: many phones, TV sets and browsers do not play it.")
    elif picture["bits"] > 8:
        yield "high-bit-depth", (
            f"{picture['bits']} bits per colour: keep them when re-encoding, or smooth areas get stripes.")
    if not re.search(r"420|gray|nv12|p010", picture["pixel_format"]):
        yield "unusual-pixel-format", (
            f"Pixel format {picture['pixel_format']}: many players support only 4:2:0.")
    if picture["rotation"] % 360:
        yield "rotation", (
            f"Turned by a mark in the file ({picture['rotation']}°): stored {stored}, shown {shown}. Some "
            f"programs ignore the mark.")
    elif abs(picture["shown_width"] - picture["width"]) > 2:
        yield "pixel-shape", (
            f"Pixels are not square: stored {stored}, shown {shown}. Places measured on a screenshot do not "
            f"fit the stored picture.")
    if picture["mark"] == "hev1":
        yield "hev1", (
            "HEVC marked \"hev1\": Apple players show no picture. Packing the file again with the mark "
            "\"hvc1\" helps, without re-encoding (package_video.py does it).")


# ---------------------------------------------------------------- time

def timing_warnings(data: dict) -> Warnings:
    if abs(data["start"]) > NOTICEABLE_SHIFT:
        yield "shifted-start", (
            f"Times inside the file begin at {data['start']:.3f} s. Players and these tools count from the "
            f"beginning of the film, raw ffprobe output does not.")
    everything = [*data["sound"], *([data["picture"]] if "picture" in data else [])]
    ends = [stream["end"] for stream in everything if stream["end"] is not None]
    if everything and max(ends, default=0.0) < data["seconds"] - NOTHING_MORE:
        where = f"after {clock(max(ends))}" if ends else "at the end"
        yield "incomplete", (
            f"There is neither picture nor sound {where}, although the file claims to last "
            f"{clock(data['seconds'])}. It is probably incomplete, for example after an interrupted "
            f"download.")
    for track in data["sound"]:
        if "picture" in data:
            yield from shift_warnings(track, data["picture"])
        if track["holes"]:
            time, length = max(track["holes"], key=lambda hole: hole[1])
            yield "holes-in-sound", (
                f"Holes in the sound ({track['track']}): {len(track['holes'])}, the longest {length:.2f} s "
                f"at {clock(time, 2)}. Programs that ignore them shift everything that follows; "
                f"audio_tools.py extract fills them.")


def shift_warnings(track: dict, picture: dict) -> Warnings:
    """Sound and picture that do not begin or end together."""
    name, shift = track["track"], track["start"] - picture["start"]
    if abs(shift) > NOTICEABLE_SHIFT:
        yield "different-start", (
            f"The sound ({name}) begins {abs(shift):.3f} s {'after' if shift > 0 else 'before'} the picture. "
            f"A track taken out by simple copying loses this shift; audio_tools.py extract keeps it.")
    if track["end"] is None and picture["end"] is None:
        return
    if track["end"] is None or picture["end"] is None:
        absent = "sound" if track["end"] is None else "picture"
        yield "different-length", (
            f"At the end of the file there is no {absent} ({name}); --thorough shows where it ends.")
        return
    longer = track["end"] - picture["end"]
    if abs(longer) > LENGTH_DIFFERENCE:
        first, second = ("sound", "picture") if longer > 0 else ("picture", "sound")
        yield "different-length", f"The {first} ends {abs(longer):.1f} s after the {second} ({name})."


# ---------------------------------------------------------------- tracks

def track_warnings(data: dict) -> Warnings:
    for problem in data["misplaced"]:
        yield "misplaced-track", (
            f"The {problem}. Packing the file again (package_video.py) puts subtitles in their places. Sound "
            f"has to be taken out first (audio_tools.py extract) and added as a new track.")
    for track in data["sound"]:
        name, average = track["track"], track.get("loudness", 0.0)
        if track.get("peak", -99.0) > 0:
            yield "clipping", (
                f"Peaks of the sound ({name}) reach {track['peak']:+.1f} dB, above the highest value of 0: "
                f"some players distort them. audio_tools.py normalize lowers them.")
        if average <= SILENT:
            yield "silent", f"The track {name} is silent."
        elif average < QUIET:
            yield "quiet", f"The sound ({name}) is quiet: {average:.1f} LUFS."
    everything = data["sound"] + data["subtitles"]
    nameless = ", ".join(track["track"] for track in everything if track["language"] in ("und", ""))
    if nameless:
        yield "no-language", f"No language given for {nameless}; players choose tracks by language."
    pictures = ", ".join(track["track"] for track in data["subtitles"] if track["kind"] == "bitmap")
    if pictures:
        yield "bitmap-subtitles", (
            f"Subtitles stored as pictures ({pictures}): to edit or translate them, the text must first be "
            f"read from the pictures (OCR).")
