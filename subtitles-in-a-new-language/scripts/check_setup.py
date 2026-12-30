#!/usr/bin/env python3
"""check_setup.py -- what is installed for making subtitles in the given languages, and what is missing.

Usage:
  check_setup.py --source ja --target de            Japanese source, German subtitles
  check_setup.py --source ko,en --target es,fr      several languages at once

Output: a table of components and, for missing ones, the install command for this system.
Exit code 0 = work can start, 1 = something essential is missing.
"""
import argparse

from common import requirements as req
from common.languages import Language, language
from common.sounds import LIBRARY, is_chinese
from common.system import SYSTEM, setup_console


def text_readers(sources: list[Language]) -> list[req.Component]:
    """Vision and PaddleOCR, each only if it knows every source language."""
    purpose = "text from the picture"
    found = []
    if SYSTEM == "Darwin" and all(lang.ocr.get("vision") for lang in sources):
        state = "built into macOS" if req.command_line_tools() else None
        found.append(req.Component("Vision (macOS)", f"{purpose}; faster, downloads nothing", state,
                                   "xcode-select --install", group=purpose))
    if all(lang.ocr.get("paddle") for lang in sources):
        found.append(req.Component("PaddleOCR", f"{purpose}; stronger for East Asian scripts",
                                   req.module_state("paddleocr", "paddleocr"),
                                   "python3 -m pip install paddleocr paddlepaddle   "
                                   "(in an environment of its own, Python 3.10 to 3.13)",
                                   group=purpose))
    if not found:
        names = ", ".join(lang.name for lang in sources)
        found.append(req.Component("a text reader", f"{purpose}; Vision and PaddleOCR do not know {names}",
                                   None, "another program has to read the picture"))
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="en", help="source languages, separated by commas")
    ap.add_argument("--target", default="en", help="subtitle languages, separated by commas")
    options = ap.parse_args()
    sources = [language(code) for code in options.source.split(",")]
    targets = [language(code) for code in options.target.split(",")]
    one_per_script = {lang.script: lang for lang in targets}.values()
    fonts = [req.Component(f"font: {lang.name}", "styled subtitles", req.font_for(lang),
                           f"e.g. {lang.fonts[-1]} (fonts.google.com)") for lang in one_per_script]
    source_names, target_names = (", ".join(lang.name for lang in group) for group in (sources, targets))
    title = f"Subtitles: {source_names} → {target_names}"
    return req.report(title, [
        *req.ffmpeg(),
        req.python_library("numpy", "numpy", "analysis of picture and sound"),
        req.python_library("pillow", "PIL", "reading and writing pictures"),
        *text_readers(sources),
        req.speech_to_text(),
        *([req.Component(LIBRARY, "comparing Chinese with speech by its sound; useful, not required",
                         req.module_state(LIBRARY), f"python3 -m pip install {LIBRARY}")]
          if any(map(is_chinese, sources)) else []),
        *fonts,
        req.subtitle_preview(),
    ])


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
