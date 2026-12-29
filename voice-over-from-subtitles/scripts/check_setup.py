#!/usr/bin/env python3
"""check_setup.py -- what is installed on this computer for recording a voice-over, and what is missing.

Usage:
  check_setup.py

Output: a table of components and, for missing ones, the install command for this system.
Exit code 0 = work can start, 1 = something essential is missing.
Of the key for ElevenLabs only its presence is shown, never the key itself.
"""
import argparse
import os

from common import requirements as req
from common.system import setup_console


def elevenlabs() -> req.Component:
    """The service that speaks."""
    names = [name for name in ("ELEVENLABS_API_KEY", "ELEVENLABS_API_KEY_FILE") if os.environ.get(name)]
    return req.Component("ElevenLabs", "the voice; outside, paid service", "key is set" if names else None,
                         "an account at elevenlabs.io, and a key for text to speech in ELEVENLABS_API_KEY")


def main() -> int:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    return req.report("Voice-over from subtitles", [
        *req.ffmpeg(),
        req.python_library("numpy", "numpy", "cutting and mixing recordings"),
        elevenlabs(),
        req.speech_to_text(),
    ])


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
