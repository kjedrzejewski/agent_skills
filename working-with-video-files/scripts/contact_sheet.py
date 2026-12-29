#!/usr/bin/env python3
"""contact_sheet.py -- pictures from chosen moments of a film on one sheet, each labelled with its time.

Usage:
  contact_sheet.py movie.mkv -o overview.png                          24 pictures from the whole film
  contact_sheet.py movie.mkv 12.5 1:03.2 0:05:00 -o sheet.png         these moments
  contact_sheet.py movie.mkv --subtitles movie.ja.srt -o cues.png     the middle of every subtitle
  contact_sheet.py movie.mkv 83.4 --zoom 10%:75%:80%:20% --width 1400 -o text.png         a part, enlarged
  contact_sheet.py movie.mkv --start 10:00 --end 10:01 --count 99 --columns 5 -o second.png    every frame

Output: a PNG or JPEG picture, depending on the file name. When the pictures do not fit on one sheet
(--columns × --rows), they go to overview_01.png, overview_02.png… and interrupted work continues with the
first missing sheet. The label above a picture is the time at which this very frame appears, on the same clock
as in a player, so it can be copied into other commands. With --subtitles the number of the subtitle stands
before it.

How it works: the picture of a moment is the last frame that began before it (or up to 5 ms later, because
copied times are often rounded). Moments close to each other are decoded in one go, distant ones separately,
always from the nearest keyframe, and up to three such stretches at the same time. Therefore pictures from the
whole length of a 4K film take seconds, not minutes.
"""
from __future__ import annotations

import argparse
import io
import re
from pathlib import Path

from common.system import rerun_with

rerun_with("numpy", how_to_install="Install it with: python3 -m pip install numpy pillow")
rerun_with("PIL", how_to_install="Install it with: python3 -m pip install pillow")

from PIL import Image, ImageDraw, ImageFont                                     # noqa: E402

from common.media import (clock, frames, parse_region, parse_time, picture_shape,           # noqa: E402
                          video_info)
from common.subtitles import read_subtitles                                     # noqa: E402
from common.system import Progress, fail, setup_console, write_file             # noqa: E402
from measuring.pictures import pictures_at                                      # noqa: E402

BACKGROUND, LABEL_COLOUR = (32, 32, 32), (255, 220, 60)
MARGIN = 4                  # pixels between pictures
SMALLEST_PART = 4           # pixels; a smaller part of the picture shows nothing


# ---------------------------------------------------------------- which moments

def evenly_spread(path: str, start: float, end: float, count: int) -> list[float]:
    """The middle of each of `count` equal parts; every frame once when there are fewer frames than that."""
    if count >= (end - start) * video_info(path).fps:
        return [time for time, _ in frames(path, start, end, size=(16, 16), pix_fmt="gray")]
    return [start + (k + 0.5) * (end - start) / count for k in range(count)]


def wanted_moments(args: argparse.Namespace) -> list[tuple[float, str]]:
    """(time, text put before the time in the label)."""
    length = video_info(args.file).duration
    start = parse_time(args.start) if args.start else 0.0
    end = min(parse_time(args.end), length) if args.end else length
    if not 0 <= start < end:
        fail(f"--start and --end: expected two times within {clock(length, 1)}, the first one earlier", 2)
    if args.times:
        times = [parse_time(text) for text in args.times]
        outside = [text for text, time in zip(args.times, times) if not 0 <= time <= length]
        if outside:
            fail(f"The film is {clock(length, 1)} long, so there is no picture at {', '.join(outside)}", 2)
        return [(time, "") for time in times]
    if args.subtitles:
        middles = [((s.start + s.end) / 2, f"#{s.number}  ") for s in read_subtitles(args.subtitles)]
        chosen = [moment for moment in middles if start <= moment[0] < end]
        if not chosen:
            fail(f"No subtitle of {args.subtitles} lies between {clock(start)} and {clock(end)}")
        return chosen
    return [(time, "") for time in evenly_spread(args.file, start, end, args.count)]


# ---------------------------------------------------------------- the sheet

def label_font(size: int) -> ImageFont.ImageFont:
    """The font that comes with Pillow, so the labels look the same on every computer."""
    try:
        return ImageFont.load_default(size=size)
    except TypeError:                           # Pillow before 10.1 has only one small size
        return ImageFont.load_default()


def draw_sheet(pictures: list[tuple[str, "object"]], columns: int) -> Image.Image:
    """One image from (label, picture) pairs, row by row."""
    height, width = pictures[0][1].shape[:2]
    font_size = min(40, max(12, width // 22))
    strip = font_size * 3 // 2                  # the label has its own strip, so it never covers the picture
    columns = min(columns, len(pictures))
    rows = -(-len(pictures) // columns)
    cell_width, cell_height = width + MARGIN, height + strip + MARGIN
    sheet = Image.new("RGB", (columns * cell_width + MARGIN, rows * cell_height), BACKGROUND)
    draw, font = ImageDraw.Draw(sheet), label_font(font_size)
    for i, (label, picture) in enumerate(pictures):
        x, y = MARGIN + i % columns * cell_width, i // columns * cell_height
        draw.text((x + 2, y + strip // 2), label, fill=LABEL_COLOUR, font=font, anchor="lm")
        sheet.paste(Image.fromarray(picture), (x, y + strip))
    return sheet


def save_sheet(sheet: Image.Image, path: Path) -> None:
    data = io.BytesIO()
    sheet.save(data, Image.registered_extensions()[path.suffix.lower()], quality=90)
    write_file(path, data.getvalue())


def sheet_files(output: Path, count: int) -> list[Path]:
    """sheet.png, or sheet_01.png, sheet_02.png… when there are more of them."""
    if count == 1:
        return [output]
    digits = max(2, len(str(count)))
    return [output.with_name(f"{output.stem}_{i:0{digits}d}{output.suffix}") for i in range(1, count + 1)]


# ---------------------------------------------------------------- the program

def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", help="the film")
    parser.add_argument("times", nargs="*", metavar="TIME", help="moments: 83.5, 1:23.5 or 0:01:23.5")
    parser.add_argument("-o", "--output", required=True, type=Path, help="the sheet, .png or .jpg")
    parser.add_argument("--start", help="beginning of the examined part (default: of the film)")
    parser.add_argument("--end", help="end of the examined part (default: of the film)")
    parser.add_argument("--count", type=int, default=24, help="pictures, evenly spread (default 24)")
    parser.add_argument("--subtitles", metavar="FILE", help="a picture from the middle of every subtitle")
    parser.add_argument("--zoom", metavar="X:Y:W:H", help="only this part of the picture, pixels or percent")
    parser.add_argument("--columns", type=int, default=4, help="pictures in a row (default 4)")
    parser.add_argument("--rows", type=int, default=6, help="most rows on one sheet (default 6)")
    parser.add_argument("--width", type=int, default=480, help="pixels, of one picture (default 480)")
    parser.add_argument("--overwrite", action="store_true", help="make sheets that exist already once more")
    args = parser.parse_args()
    if args.times and (args.subtitles or args.start or args.end):
        parser.error("give either the moments themselves, or --start, --end or --subtitles")
    if min(args.count, args.columns, args.rows) < 1 or args.width < 16:
        parser.error("--count, --columns and --rows start from 1, --width from 16")
    if args.output.suffix.lower() not in (".png", ".jpg", ".jpeg"):
        parser.error("the name of the sheet must end with .png or .jpg")
    if args.zoom and not re.fullmatch(r"[\d.]+%?(:[\d.]+%?){3}", args.zoom):
        parser.error("--zoom: expected x:y:width:height, for example 10%:75%:80%:20%")
    return args


def main() -> int:
    args = parse_arguments()
    shape = picture_shape(args.file)
    region = parse_region(args.zoom or "0:0:100%:100%", shape.width, shape.height)
    if min(region[2:]) < SMALLEST_PART:
        fail(f"--zoom {args.zoom}: there is no picture in this place; it has {shape.width}×{shape.height} "
             f"pixels", 2)
    height = max(2, round(args.width * region[3] / (region[2] * shape.pixel)))
    moments = wanted_moments(args)
    per_sheet = args.columns * args.rows
    groups = [moments[i:i + per_sheet] for i in range(0, len(moments), per_sheet)]
    files = sheet_files(args.output, len(groups))
    if len(files) == 1 and files[0].exists() and not args.overwrite:
        fail(f"{files[0]} exists already; choose another name or add --overwrite")
    progress = Progress("pictures", len(moments))
    for number, (path, group) in enumerate(zip(files, groups)):
        if path.exists() and not args.overwrite:
            print(f"{path}: exists already, left as it is (--overwrite makes it once more)", flush=True)
            continue
        found = pictures_at(args.file, [time for time, _ in group], size=(args.width, height), region=region)
        labels = [f"{prefix}{clock(time, 3)}" for (_, prefix), (time, _) in zip(group, found)]
        save_sheet(draw_sheet([(label, frame[1]) for label, frame in zip(labels, found)], args.columns), path)
        count = f"{len(group)} picture{'' if len(group) == 1 else 's'}"
        print(f"{path}: {count}, from {labels[0]} to {labels[-1]}", flush=True)
        progress.update(number * per_sheet + len(group))
    return 0


if __name__ == "__main__":
    setup_console()
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        fail("\nInterrupted; finished sheets stay, and the same command makes the rest.")
