#!/usr/bin/env python3
r"""read_screen_text.py -- lists the texts seen in the picture: signs, captions, cards, documents, screens.

Usage:
  read_screen_text.py movie.mkv --lang de -o movie.screen
  read_screen_text.py movie.mkv --lang ko,en --skip 5%:80%:90%:18% -o movie.screen    without the subtitles
  read_screen_text.py film.mkv --lang ja --area 0:140:1920:800 -o film.screen         without the black bars
  read_screen_text.py movie.mkv --lang es --start 1:23 --end 1:31 --fps 25 -o sign    one text, every frame

Output:
  movie.screen.md      a table: from–to | seconds | place in % of the picture (left,top,right,bottom) | text.
                       "\n" is a line break inside a text. Limits are exact to the frame; "~" marks those that
                       are only as exact as the distance between two readings, because the text moves.
                       A watermark is one row at the top, and the credits are one row, too.
  movie.screen.jsonl   all readings, frame by frame: [text, confidence, left, top, right, bottom]

How it works: one frame per second is read (--fps), which finds every text a viewer has time to read. The same
text at about the same place in consecutive frames is one entry; lines that stand together are joined into a
card. Then all frames around the first and the last reading are compared to find the exact limits. The list
still holds much that nobody needs to translate: choosing what matters is the next step. Interrupted work
continues with the same command.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from common.languages import Language, language
from common.media import clock, frames, parse_region, video_info
from common.system import Progress, fail, rerun_with, setup_console, write_file

rerun_with("numpy", how_to_install="python3 -m pip install numpy pillow")   # another Python may have it
import numpy as np                                                          # noqa: E402

from ocr import ENGINES, Reader, ReaderError, reader                        # noqa: E402
from picture_text.limits import find_exact_limits                           # noqa: E402
from picture_text.lines import Box, Line, around, lines_of                  # noqa: E402
from picture_text.options import positive, stretch_of, whole_positive          # noqa: E402
from picture_text.screen import (ScreenText, fold_credits, fold_watermarks, # noqa: E402
                                 follow_texts, is_noise, join_cards)
from picture_text.work import Journal, read_ahead                           # noqa: E402

WIDTH = 2560                # px; larger pictures are reduced to it; small print is still readable
GAP = 0.03                  # part of the width; a wider gap in a line separates two texts, e.g. two columns
READ_AT_ONCE = 16           # frames
SAME_PICTURE = 0.05         # mean difference of brightness (0 to 255) up to which two frames are the same
                            # picture; a new line on a slide changes it by a few tenths only
SHORT_STRETCH = 60.0        # s; in a shorter piece of a film nothing is taken for a watermark or credits
NEARLY_EVERY = 0.9          # part of the frame rate from which --fps means every frame

Frames = list[tuple[float, list[Line]]]             # (time, lines of text with boxes in % of the picture)


# ---------------------------------------------------------------- reading frames

def read_frames(video: Path, ocr: Reader, area: tuple[int, int, int, int], fps: float | None,
                start: float, end: float, journal: Journal) -> Frames:
    """Lines of text in the sampled frames, or in every single one if `fps` is None."""
    info = video_info(video)
    scale = min(1.0, WIDTH / area[2])
    size = (max(8, round(area[2] * scale)), max(8, round(area[3] * scale)))
    begin = start if journal.position is None else journal.position
    to_next = 1 / fps if fps else 0.5 / float(info.fps)
    progress = Progress("reading the picture", end - start)
    batch: list[tuple[float, np.ndarray]] = []
    previous: tuple[np.ndarray, list] | None = None         # a small copy of the last picture; its texts

    def read_batch() -> None:
        """Read the frames that differ from the one before; the others say the same as it."""
        nonlocal previous
        small = [picture[::8, ::8, 1].astype(np.int16) for _, picture in batch]
        before = [previous[0] if previous else None, *small[:-1]]
        is_new = [b is None or np.abs(s - b).mean() > SAME_PICTURE for s, b in zip(small, before)]
        answers = iter(ocr.read([picture for (_, picture), new in zip(batch, is_new) if new]))
        entries = []
        for (time, _), new, copy in zip(batch, is_new, small):
            texts = previous[1] if previous else []
            if new:
                texts = [_as_row(line, area, scale, info) for line in lines_of(next(answers), GAP * size[0])]
            previous = (copy, texts)
            entries.append({"start": round(time, 3), "texts": texts})
        journal.save(entries, batch[-1][0] + to_next)
        progress.update(batch[-1][0] - start)
        batch.clear()

    for item in read_ahead(frames(video, begin, end, fps=fps, region=area, size=size), READ_AT_ONCE):
        batch.append(item)
        if len(batch) == READ_AT_ONCE:
            read_batch()
    if batch:
        read_batch()
    return [(entry["start"], [Line(text, confidence, tuple(box))
                              for text, confidence, *box in entry["texts"]]) for entry in journal.entries]


def _as_row(line: Line, area: tuple[int, int, int, int], scale: float, info) -> list:
    """[text, confidence, left, top, right, bottom], the place in % of the whole picture."""
    left, top, right, bottom = (value / scale for value in line.box)
    box = ((area[0] + left) / info.width, (area[1] + top) / info.height,
           (area[0] + right) / info.width, (area[1] + bottom) / info.height)
    return [line.text, round(line.confidence, 2), *(round(100 * min(1.0, max(0.0, v)), 1) for v in box)]


# ---------------------------------------------------------------- the list

def list_texts(seen: Frames, skipped: list[Box], ocr: Reader, step: float, keep_all: bool,
               whole_film: bool) -> list[ScreenText]:
    """Texts worth listing. Watermarks and credits, which only a longer look can tell, become one row each."""
    def is_skipped(line: Line) -> bool:
        x, y = (line.box[0] + line.box[2]) / 2, (line.box[1] + line.box[3]) / 2
        return any(left <= x <= right and top <= y <= bottom for left, top, right, bottom in skipped)

    seen = [(time, [line for line in lines if not is_skipped(line)]) for time, lines in seen]
    texts = follow_texts(seen)
    if not keep_all:
        texts = [text for text in texts if not is_noise(text, ocr.is_sure)]
    if not whole_film or not seen:
        return texts
    return fold_credits(fold_watermarks(texts, seen[-1][0] - seen[0][0] + step, step), seen)


def write_table(path: Path, video: Path, texts: list[ScreenText], step: float) -> int:
    """The table for people and agents; returns the number of its rows."""
    rows = []
    for card in join_cards(texts, step):
        exact = all(text.exact for text in card)
        first = min(text.first for text in card)
        last = max(text.last for text in card) + (0 if exact else step)     # at the latest
        place = ",".join(f"{value:.1f}" for value in around([text.boxes[0] for text in card]))
        words = "\\n".join(text.text.replace("|", "\\|") for text in card)
        note = f" ({card[0].note})" if card[0].note else ""
        limits = f"{'' if exact else '~'}{clock(first, 2)}–{clock(last, 2)}"
        rows.append(f"| {limits} | {last - first:.1f} | {place} | {words}{note} |\n")
    write_file(path, f"# Text in the picture: {video.name}\n\n"
                     "| from–to | seconds | place in % (left,top,right,bottom) | text |\n"
                     "|---|---|---|---|\n" + "".join(rows))
    return len(rows)


# ---------------------------------------------------------------- command line

def read_film(options: argparse.Namespace, languages: list[Language]) -> int:
    """The whole way: read frames, make the list, find the exact limits, write the results."""
    video, info = Path(options.video), video_info(options.video)
    start, end = stretch_of(info, options.start, options.end)
    area = parse_region(options.area, info.width, info.height)
    every_frame = options.fps > NEARLY_EVERY * info.fps
    step = 1 / float(info.fps) if every_frame else 1 / options.fps

    base = Path(options.output)
    base = base.with_suffix("") if base.suffix in (".md", ".jsonl") else base
    table, readings = base.with_name(f"{base.name}.md"), base.with_name(f"{base.name}.jsonl")
    if table.exists() and not options.overwrite:
        fail(f"{table} already exists (--overwrite replaces it).")
    settings = {"video": str(video.resolve()), "changed": video.stat().st_mtime, "area": area, "step": step,
                "start": start, "end": end, "languages": options.lang, "engine": options.engine}

    with reader(languages, options.engine, options.workers) as ocr:
        journal = Journal(base.with_name(f"{base.name}.part.jsonl"), settings)
        if journal.position is not None:
            print(f"Continuing from {clock(journal.position)}.")
        how_often = "every frame" if every_frame else f"one frame every {step:.2g} s"
        print(f"Reading {clock(end - start)} of film with {ocr.name}, {how_often}.", flush=True)
        seen = read_frames(video, ocr, area, None if every_frame else options.fps, start, end, journal)
        whole_film = end - start >= min(SHORT_STRETCH, 0.9 * info.duration)
        skipped = [_in_percent(parse_region(r, info.width, info.height), info) for r in options.skip]
        texts = list_texts(seen, skipped, ocr, step, options.all, whole_film)
    rows = [json.dumps({"time": entry["start"], "texts": entry["texts"]}, ensure_ascii=False)
            for entry in journal.entries]
    write_file(readings, "".join(f"{row}\n" for row in rows))

    single = [text for text in texts if not text.note]
    if every_frame:
        for text in single:
            text.last, text.exact = text.last + step, True
    else:
        find_exact_limits(video, single, step)
    print(f"{write_table(table, video, texts, step)} rows → {table}\n{len(seen)} frames read → {readings}")
    journal.remove()
    return 0


def _in_percent(region: tuple[int, int, int, int], info) -> Box:
    x, y, width, height = region
    return (100 * x / info.width, 100 * y / info.height,
            100 * (x + width) / info.width, 100 * (y + height) / info.height)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--lang", required=True,
                    help="languages of the texts, separated by commas, the main one first")
    ap.add_argument("-o", "--output", required=True, metavar="NAME",
                    help="beginning of the names of the result files")
    ap.add_argument("--area", default="0:0:100%:100%", metavar="X:Y:W:H",
                    help="read only this part of the picture, in pixels or %% (default: all of it)")
    ap.add_argument("--skip", action="append", default=[], metavar="X:Y:W:H",
                    help="ignore texts in this region, e.g. the subtitles; may be given several times")
    ap.add_argument("--fps", type=positive, default=1.0,
                    help="frames read per second (default 1); the frame rate of the film = every frame")
    ap.add_argument("--start", default="0", metavar="TIME", help="read only from here, e.g. 1:23.5")
    ap.add_argument("--end", metavar="TIME", help="read only up to here")
    ap.add_argument("--all", action="store_true", help="also list short, unsure readings, probably noise")
    ap.add_argument("--engine", choices=("auto", *ENGINES), default="auto", help="text reader")
    ap.add_argument("--workers", type=whole_positive, metavar="N",
                    help="processes of the reader (default: as many as memory allows)")
    ap.add_argument("--overwrite", action="store_true", help="replace an existing result")
    options = ap.parse_args()
    try:
        return read_film(options, [language(code) for code in options.lang.split(",")])
    except ReaderError as problem:
        fail(f"The text reader stopped: {problem}\nThe same command continues from the last saved place.")
    except KeyboardInterrupt:
        fail("\nInterrupted. The same command continues from the last saved place.")


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
