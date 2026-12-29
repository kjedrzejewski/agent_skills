"""options.py -- values of command line options that need a check before a long run."""
from __future__ import annotations

import argparse

from common.media import Video, clock, parse_time
from common.system import fail


def positive(text: str) -> float:
    """For argparse: a number greater than 0."""
    try:
        number = float(text)
    except ValueError:
        number = 0.0
    if not 0 < number < float("inf"):
        raise argparse.ArgumentTypeError(f"\"{text}\" is not a number greater than 0")
    return number


def whole_positive(text: str) -> int:
    """For argparse: 1, 2, 3 …"""
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"\"{text}\" is not a whole number from 1 up")
    return int(text)


def stretch_of(info: Video, start: str, end: str | None) -> tuple[float, float]:
    """The part of the film to read, from --start and --end, in seconds."""
    first = max(0.0, parse_time(start))
    last = min(parse_time(end), info.duration) if end else info.duration
    if first >= last:
        fail(f"Nothing to read between {clock(first)} and {clock(last)}. The film lasts "
             f"{clock(info.duration)}, and --end has to be later than --start.")
    return first, last
