#!/usr/bin/env python3
"""check_setup.py -- what is installed on this computer for working with video files, and what is missing.

Usage:
  check_setup.py

Output: a table of components and, for missing ones, the install command for this system.
Exit code 0 = work can start, 1 = something essential is missing.
"""
import argparse

from common import requirements as req
from common.system import setup_console


def main() -> int:
    argparse.ArgumentParser(description=__doc__,
                            formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    return req.report("Working with video files", [
        *req.ffmpeg(encoders=("libx264", "libx265")),
        req.python_library("numpy", "numpy", "analysis of picture and sound"),
        req.python_library("pillow", "PIL", "contact sheets, previews of subtitles"),
        req.subtitle_preview(),
    ])


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
