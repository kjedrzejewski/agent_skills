#!/usr/bin/env python3
"""file_info.py -- what a film file contains, in a few lines, and what may cause trouble with it.

Usage:
  file_info.py movie.mkv                     a short description and the list "Watch out for"
  file_info.py part1.mp4 part2.mp4           several files, one after another
  file_info.py movie.mkv --thorough          also reads the file from beginning to end
  file_info.py movie.mkv --json              the same data for another program

Output: container, length, picture, audio tracks, subtitles, chapters. The names 0:a:0, 0:s:1 are those that
ffmpeg and the other tools take (first audio track, second subtitle track). Every entry of "Watch out for"
says what the feature means in practice. Exit code 1 = a file could not be read.

How it works: most of the data comes from the headers of the file. Headers are often silent or wrong about the
spacing of frames and about interlacing, so both are checked on the content: in three places of the file, or
with --thorough in the whole file. --thorough also looks for holes in the sound, for tracks that lie in the
file too far behind their picture, and measures the loudness of every track, which takes from a few seconds to
a minute for an hour of film.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import re
import sys
from pathlib import Path

from common.system import rerun_with

rerun_with("numpy", how_to_install="Install it with: python3 -m pip install numpy")

from common.interleaving import misplaced                                       # noqa: E402
from common.media import (clock, duration, picture_shape, probe, streams, turn_of,         # noqa: E402
                          video_info)
from common.system import fail, setup_console                                   # noqa: E402
from common.tracks import BITMAP_SUBTITLES                                      # noqa: E402
from measuring.sound import language_name, loudness                             # noqa: E402
from measuring.timing import (Packets, frame_times, holes, median, read_packets, scan_type,     # noqa: E402
                              track_start)
from measuring.watch_out import warnings                                        # noqa: E402

PLACE_SECONDS = 20.0            # length of each of the three places in which the content is checked

CONTAINERS = {"mov,mp4,m4a,3gp,3g2,mj2": "MP4/MOV", "matroska,webm": "Matroska/WebM",
              "mpegts": "MPEG transport stream"}
CODECS = {"h264": "H.264", "hevc": "HEVC (H.265)", "av1": "AV1", "vp9": "VP9", "vp8": "VP8",
          "mpeg2video": "MPEG-2", "aac": "AAC", "ac3": "AC-3", "eac3": "E-AC-3", "dts": "DTS",
          "truehd": "TrueHD", "opus": "Opus", "mp3": "MP3", "flac": "FLAC", "subrip": "SRT", "ass": "ASS",
          "webvtt": "WebVTT", "mov_text": "MP4 text", "hdmv_pgs_subtitle": "PGS",
          "dvd_subtitle": "VobSub", "dvb_subtitle": "DVB", "xsub": "XSUB", "pcm_s16le": "PCM 16 bit",
          "pcm_s24le": "PCM 24 bit"}
HDR_CURVES = {"smpte2084": "HDR10 (PQ)", "arib-std-b67": "HLG"}

Parts = list[dict[int, Packets]]    # {stream number: packets} for every checked part of the file


# ---------------------------------------------------------------- collecting the data

def describe_track(stream: dict, number: int, kind: str) -> dict:
    """What audio and subtitle tracks have in common."""
    tags, disposition = stream.get("tags", {}), stream.get("disposition", {})
    return {"track": f"0:{kind}:{number}", "codec": stream.get("codec_name", "?"),
            "language": tags.get("language", "und"), "title": tags.get("title", ""),
            "default": bool(disposition.get("default")), "forced": bool(disposition.get("forced"))}


def limits(path: str, stream: dict, parts: Parts, file_start: float) -> dict:
    """When a stream starts and ends; the end is None when nothing of it is left in the last checked place."""
    start = track_start(path, stream)
    last = parts[-1].get(stream["index"])
    ends = [time + length for time, length in zip(last.starts, last.lengths)] if last else []
    return {"start": round(start - file_start, 3), "end": round(max(ends) - file_start, 3) if ends else None}


def describe_picture(path: str, places: list[float]) -> dict:
    info, stream, shape = video_info(path), streams(path, "video")[0], picture_shape(path)
    dolby = any("DOVI" in data.get("side_data_type", "") for data in stream.get("side_data_list", []))
    bits = re.search(r"(?:p|gray)(9|10|12|14|16)(?:le|be)?$", info.pix_fmt)
    frames, _, seconds = stream.get("avg_frame_rate", "0/0").partition("/")
    average = int(frames) / int(seconds) if int(seconds or 0) else float(info.fps)
    can_be_interlaced = info.height <= 1088 and info.fps <= 31      # there are no other interlaced formats
    mark = stream.get("codec_tag_string", "")
    return {"codec": info.codec, "profile": stream.get("profile", ""), "mark": "" if "[" in mark else mark,
            "width": stream["width"], "height": stream["height"],
            "shown_width": round(shape.width * shape.pixel), "shown_height": shape.height,
            "rotation": turn_of(stream), "fps": round(float(info.fps), 3), "fps_exact": str(info.fps),
            "average_fps": round(average, 3),
            "bits": int(bits[1]) if bits else 8, "pixel_format": info.pix_fmt,
            "hdr": "Dolby Vision" if dolby else HDR_CURVES.get(stream.get("color_transfer", ""), ""),
            "scan": scan_type(path, places) if can_be_interlaced else "progressive"}


def describe_frames(path: str, stream: dict, parts: Parts, file_start: float) -> dict:
    times = frame_times([part[stream["index"]] for part in parts if stream["index"] in part])
    return limits(path, stream, parts, file_start) | {
        "usual_step": round(times.usual, 4), "uneven_share": round(times.uneven, 4),
        "repeated_times": [round(time - file_start, 3) for time in times.repeated],
        "missing_times": [(round(time - file_start, 3), round(step, 3)) for time, step in times.missing],
        "keyframe_distance": round(median(times.keyframes), 2),
        "longest_keyframe_distance": round(max(times.keyframes, default=0.0), 2)}


def describe_sound(path: str, stream: dict, number: int, parts: Parts, file_start: float,
                   thorough: bool) -> dict:
    found = holes([part[stream["index"]] for part in parts if stream["index"] in part])
    track = describe_track(stream, number, "a") | limits(path, stream, parts, file_start) | {
        "channels": stream.get("channels", 0), "layout": stream.get("channel_layout", ""),
        "rate": int(stream.get("sample_rate", 0)), "bit_rate": int(stream.get("bit_rate") or 0),
        "holes": [(round(time - file_start, 3), round(length, 3)) for time, length in found]}
    if thorough:
        level = loudness(path, track["track"])
        track |= {"loudness": level.average, "loudness_range": level.range, "peak": level.peak}
    return track


def other_content(stream: dict) -> str:
    """Name of what is neither picture nor sound nor subtitles: a font, a cover, a time code of a camera."""
    if stream.get("disposition", {}).get("attached_pic"):
        return "cover picture"
    if stream.get("codec_type") == "attachment":
        return stream.get("tags", {}).get("filename", "attachment")
    return f"data ({stream.get('codec_tag_string', '?')})" if stream.get("codec_type") == "data" else ""


def describe(path: str, thorough: bool) -> dict:
    """Everything about one file, ready for printing or JSON."""
    info, length = probe(path), duration(path)
    places = [0.0, length / 2, max(0.0, length - PLACE_SECONDS)]
    whole = thorough or length <= len(places) * PLACE_SECONDS
    parts = [read_packets(path)] if whole else [
        *(read_packets(path, place, PLACE_SECONDS) for place in places[:-1]), read_packets(path, places[-1])]
    container, file_start = info["format"]["format_name"], float(info["format"].get("start_time") or 0)
    data = {"file": path, "container": CONTAINERS.get(container, container), "seconds": round(length, 3),
            "bytes": Path(path).stat().st_size, "bit_rate": int(info["format"].get("bit_rate") or 0),
            "start": file_start, "chapters": len(info["chapters"]),
            "checked": "whole file" if whole else "three places"}
    if streams(path, "video"):
        data["picture"] = describe_picture(path, places) | describe_frames(
            path, streams(path, "video")[0], parts, file_start)
    data["sound"] = [describe_sound(path, stream, i, parts, file_start, thorough)
                     for i, stream in enumerate(streams(path, "audio"))]
    data["subtitles"] = [describe_track(stream, i, "s")
                         | {"kind": "bitmap" if stream.get("codec_name") in BITMAP_SUBTITLES else "text"}
                         for i, stream in enumerate(streams(path, "subtitle"))]
    data["other"] = [name for name in map(other_content, info["streams"]) if name]
    data["misplaced"] = misplaced(Path(path)) if whole else []
    data["warnings"] = [{"code": code, "text": text} for code, text in warnings(data)]
    return data


# ---------------------------------------------------------------- printing

def bit_rate(value: int) -> str:
    if not value:
        return ""
    return f"{value / 1e6:.1f} Mbit/s" if value >= 1e6 else f"{value / 1000:.0f} kbit/s"


def listed(*parts: str) -> str:
    """The parts that say something, separated by commas."""
    return ", ".join(part for part in parts if part)


def picture_line(picture: dict) -> str:
    size = f"{picture['width']}×{picture['height']}"
    if (picture["shown_width"], picture["shown_height"]) != (picture["width"], picture["height"]):
        size += f" shown as {picture['shown_width']}×{picture['shown_height']}"
    known = picture["profile"] not in ("", "unknown") and not picture["profile"].isdigit()
    profile = f" {picture['profile']}" if known else ""
    keyframes = f"keyframes every {picture['keyframe_distance']:g} s" if picture["keyframe_distance"] else ""
    scan = "" if picture["scan"] == "progressive" else picture["scan"]
    rate = f"{picture['fps']:g} frames/s"
    if abs(picture["average_fps"] / picture["fps"] - 1) > 0.01:
        rate += f" (on average {picture['average_fps']:.1f})"
    return listed(CODECS.get(picture["codec"], picture["codec"]) + profile, size, rate,
                  f"{picture['bits']} bit", picture["hdr"], scan, keyframes)


def track_line(track: dict) -> str:
    kind = " (pictures)" if track.get("kind") == "bitmap" else ""
    codec = CODECS.get(track["codec"], track["codec"]) + kind
    title = f"\"{track['title']}\"" if track["title"] else ""
    level = f"{track['loudness']:.1f} LUFS" if "loudness" in track else ""
    rate = f"{track['rate'] / 1000:g} kHz" if track.get("rate") else ""
    return f"{track['track']}  " + listed(
        codec, track.get("layout", ""), rate, bit_rate(track.get("bit_rate", 0)),
        language_name(track["language"]) or "language not given", title, level,
        "default" if track["default"] else "", "forced" if track["forced"] else "")


def print_description(data: dict) -> None:
    size = data["bytes"]
    size_text = f"{size / 1e9:.2f} GB" if size >= 1e9 else f"{size / 1e6:.1f} MB"
    length = clock(data["seconds"], 1)
    rows = [("file", listed(data["container"], length, size_text, bit_rate(data["bit_rate"])))]
    if "picture" in data:
        rows.append(("picture", picture_line(data["picture"])))
    for heading in ("sound", "subtitles"):
        rows += [(heading if i == 0 else "", track_line(track)) for i, track in enumerate(data[heading])]
    if data["chapters"]:
        rows.append(("chapters", str(data["chapters"])))
    if data["other"]:
        rows.append(("other", listed(*data["other"])))
    print(data["file"])
    for heading, text in rows:
        print(f"  {heading:<10} {text}")
    print("  Watch out for:" if data["warnings"] else "  Nothing unusual.")
    for warning in data["warnings"]:
        print(f"  - {warning['text']}")
    if data["checked"] != "whole file":
        print("  (Frame times checked in three places; --thorough reads the whole file.)")
    print()


# ---------------------------------------------------------------- the program

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", metavar="FILE")
    parser.add_argument("--thorough", action="store_true", help="read the whole file, measure the loudness")
    parser.add_argument("--json", action="store_true", help="print JSON: a list, one object for each file")
    args = parser.parse_args()
    described = []
    for path in args.files:
        try:
            # with --json the progress lines go elsewhere, so that the output is nothing but JSON
            with contextlib.redirect_stdout(sys.stderr if args.json else sys.stdout):
                described.append(describe(path, args.thorough))
        except SystemExit:                      # the reason has been printed; the other files may be fine
            continue
        if not args.json:
            print_description(described[-1])
    if args.json:
        print(json.dumps(described, ensure_ascii=False, indent=1))
    return 0 if len(described) == len(args.files) else 1


if __name__ == "__main__":
    setup_console()
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        fail("\nInterrupted.")
