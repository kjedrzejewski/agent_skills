#!/usr/bin/env python3
"""package_video.py -- put sound, subtitles, chapters and fonts into a film without touching its picture.

Usage:
  package_video.py movie.mkv -o "movie [de].mkv" --audio "file=voice.m4a; lang=de; title=Voice-over; default"
  package_video.py movie.mkv -o full.mkv --subtitles "file=movie.it.ass; default" --subtitles movie.en.srt
  package_video.py movie.mkv -o movie.mp4                       the same film for phones, browsers and TV sets
  package_video.py movie.mkv -o clean.mkv --no-subtitles --drop 0:a:1
  package_video.py lecture.mp4 -o lecture.mkv --chapters chapters.txt --title "Lecture 3" --font Tablet.ttf
  package_video.py movie.mkv -o named.mkv --describe "0:a:0; lang=ja; title=Original"

A track is described by fields separated with ";" (the name of a file alone is enough):
  file=…       sound or subtitles; also a whole film, then track=0:a:1 says which track of it
  lang=…       language, such as de or German, for a rare one its three-letter code; by default taken from a
               name like movie.de.srt
  title=…      name shown in the player; by default the name of the language
  default      the track is switched on when the film starts, all others of its kind are off
  forced       subtitles only for what is said in a foreign language
  encoding=…   for old subtitle files that are not in UTF-8, for example encoding=cp1251

Chapters: lines such as "12:30 Title", the format CHAPTER01=…, or a metadata file of ffmpeg.

Output: the film with its own tracks and the added ones. A track marked "default" comes first in its kind.
MKV keeps all tracks as they are, styled subtitles together with their fonts. MP4 knows only plain subtitles,
one at a time: styles are left out, and subtitles shown together are put into one. Sound that MP4 players do
not understand is converted to AAC, and HEVC gets the mark "hvc1" that Apple devices insist on.

How it works: ffmpeg copies the picture packet by packet. The new file is written next to the target under a
temporary name and checked: every packet of the picture, all tracks with their languages and switches, the
text of added subtitles. Only then it takes its final name. The source is never changed, and a target that a
player has open is not replaced.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from common.media import video_info
from common.packaging import Extras, check_fonts, described_own_track, described_track, package
from common.results import end_like_ctrl_c
from common.system import fail, setup_console
from common.tracks import find_stream


# ---------------------------------------------------------------- the command line

def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("movie", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True, metavar="RESULT", help="MKV or MP4 file")
    parser.add_argument("--audio", action="append", default=[], metavar="TRACK", help="add a sound track")
    parser.add_argument("--subtitles", action="append", default=[], metavar="TRACK", help="add subtitles")
    parser.add_argument("--no-subtitles", action="store_true", help="leave out the subtitles the film has")
    parser.add_argument("--drop", action="append", default=[], metavar="0:a:1",
                        help="leave out one track of the film; may be repeated")
    parser.add_argument("--describe", action="append", default=[], metavar="TRACK",
                        help="another language or title for a track the film has: \"0:a:0; lang=ja; title=…\"")
    parser.add_argument("--chapters", type=Path, metavar="FILE", help="chapters instead of those of the film")
    parser.add_argument("--font", type=Path, action="append", default=[], metavar="FILE",
                        help="attach a font for styled subtitles (MKV only)")
    parser.add_argument("--title", help="title of the film")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing result")
    return parser.parse_args()


def check_options(options: argparse.Namespace, movie: Path, result: Path) -> None:
    """Refuse early what cannot work."""
    video_info(movie)                                   # stops the program when this is not a film
    check_fonts(options.font, result)
    for name in options.drop:
        if not re.fullmatch(r"0:[as]:\d+", name):
            fail(f"Cannot read --drop {name} (0:a:1 is the second sound track, 0:s:0 the first subtitles)", 2)
        find_stream(movie, name, "audio" if name[2] == "a" else "subtitle")
    if options.chapters and not options.chapters.is_file():
        fail(f"No such file: {options.chapters}", 2)


def main() -> int:
    options = parse_arguments()
    movie, result = options.movie.expanduser(), options.output.expanduser().resolve()
    check_options(options, movie, result)
    package(movie, result,
            sounds=[described_track(text, "audio") for text in options.audio],
            texts=[described_track(text, "subtitle") for text in options.subtitles],
            extras=Extras(options.chapters, options.font, options.title), dropped=tuple(options.drop),
            keep_subtitles=not options.no_subtitles,
            described=[described_own_track(text, movie) for text in options.describe], overwrite=options.overwrite)
    return 0


if __name__ == "__main__":
    setup_console()
    sys.stdout.reconfigure(line_buffering=True)         # messages keep their order when written to a file
    end_like_ctrl_c()
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        fail("\nInterrupted; nothing was changed.")
