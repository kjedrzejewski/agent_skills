#!/usr/bin/env python3
"""ocr.py -- reads text from pictures with Vision (a part of macOS) or PaddleOCR.

Usage:
  ocr.py --list                                  which readers work here
  ocr.py --list --lang ja                        the same, for Japanese
  ocr.py frame.png --lang es                     what the picture says
  ocr.py sign.jpg menu.jpg --lang ko,en          several pictures, two languages
  ocr.py frame.png --lang fr --engine paddle     with a chosen reader

Output: one line per text: confidence (0 to 1) | place in pixels (left,top,right,bottom) | text.

How it works: Vision is the faster one and downloads nothing; PaddleOCR works on every system and is stronger
for East Asian scripts. "auto" takes the first of them that is installed and knows all the languages. A high
confidence is no proof: readers mix up similar characters and are sure of it, so two readers that agree are
worth more than one that is certain.

Other scripts use it as a module:
  from ocr import reader
  with reader(["ja", "en"]) as ocr:
      for texts in ocr.read(pictures):       # numpy arrays, RGB or gray; one list of Reading per picture
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import queue
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from common.languages import Language, language
from common.requirements import command_line_tools
from common.system import SYSTEM, cache_dir, fail, python_with, rerun_with, safe_workers, setup_console

rerun_with("numpy", how_to_install="python3 -m pip install numpy pillow")   # another Python may have it
if not importlib.util.find_spec("PIL"):
    fail("The library \"pillow\" is missing: python3 -m pip install pillow")
import numpy as np                                                          # noqa: E402

ENGINES = ("vision", "paddle")          # in the order in which "auto" tries them
UNSURE_BELOW = {"vision": 0.4, "paddle": 0.85}      # a reading with less confidence is often wrong

VISION_WORKERS = 4          # more processes at once hardly speed Vision up
# PaddleOCR looks for text on a copy reduced to this many pixels and reads it from the original. The readings
# stay the same, in a third of the time and with half of the memory.
PADDLE_SIDE = 960
PADDLE_GB = (1.0, 10.0)     # memory of one process: a fixed part, and per million pixels of the reduced copy
EAST_ASIAN = ("Hans", "Hant", "Jpan")                       # one PaddleOCR model reads all three


@dataclass
class Reading:
    """One piece of text found in a picture; the box is in pixels of that picture."""
    text: str
    confidence: float
    x0: float
    y0: float
    x1: float
    y1: float


class ReaderError(Exception):
    """The reader program does not work; the message says why."""


# ---------------------------------------------------------------- choosing a reader

def problem_with(engine: str, languages: list[Language]) -> str:
    """Why the reader cannot be used here, or an empty string when it can."""
    problem = _problem_with_vision(languages) if engine == "vision" else _problem_with_paddle()
    unknown = [lang.name for lang in languages if not lang.ocr.get(engine)]
    return problem or (f"does not know {', '.join(unknown)}" if unknown else "")


def available(languages: list[Language]) -> list[str]:
    """Names of the readers that work here and know all the languages, best first."""
    return [engine for engine in ENGINES if not problem_with(engine, languages)]


def reader(languages: list, engine: str = "auto", workers: int | None = None) -> "Reader":
    """A text reader for the languages (codes or Language objects; an empty list = unknown language).

    `workers` limits the number of processes; by default it depends on the reader and on free memory."""
    languages = [language(lang) if isinstance(lang, str) else lang for lang in languages]
    if engine == "auto":
        engine = next(iter(available(languages)), "")
        if not engine:
            _fail_without_reader(languages)
    elif problem := problem_with(engine, languages):
        fail(f"The reader \"{engine}\" cannot be used: {problem}.\n"
             f"scripts/ocr.py --list shows what works here.")
    return Reader(engine, languages, workers)


def _fail_without_reader(languages: list[Language]) -> None:
    names = ", ".join(lang.name for lang in languages) or "text"
    reasons = "\n".join(f"  {engine}: {problem_with(engine, languages)}" for engine in ENGINES)
    source = f" --source {','.join(lang.code for lang in languages)}" if languages else ""
    fail(f"No text reader here can read {names}:\n{reasons}\n"
         f"scripts/check_setup.py{source} shows how to install one.")


# ---------------------------------------------------------------- readers run in processes of their own

class Worker:
    """One helper process. It gets a picture on its input (a line "WIDTH HEIGHT CHANNELS" and the pixels) and
    answers with one line of JSON, so no files are needed in between."""

    def __init__(self, command: list[str]):
        self.command = command
        self.process: subprocess.Popen | None = None

    def ask(self, picture: np.ndarray) -> list[Reading]:
        message = ""
        for _ in range(2):                                  # a process that crashed gets a second chance
            answer = self._send(picture)
            if answer.endswith(b"\n"):
                return [Reading(*fields) for fields in json.loads(answer)]
            message = self._last_words()
            self.stop()
        raise ReaderError(message or "the reader stopped without a message")

    def _send(self, picture: np.ndarray) -> bytes:
        if not self.process:
            self.messages = tempfile.TemporaryFile()
            self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=self.messages)
        height, width = picture.shape[:2]
        channels = 1 if picture.ndim == 2 else 3
        try:
            self.process.stdin.write(f"{width} {height} {channels}\n".encode() + picture.tobytes())
            self.process.stdin.flush()
            return self.process.stdout.readline()
        except OSError:                                     # the process is gone
            return b""

    def _last_words(self) -> str:
        """The last line it wrote; in Python that is the reason of the failure."""
        self.process.wait()
        self.messages.seek(0)
        lines = self.messages.read().decode("utf-8", "replace").strip().splitlines()
        return lines[-1][:400] if lines else ""

    def stop(self) -> None:
        """Close its input: the process finishes the current picture and ends."""
        if not self.process:
            return
        try:
            self.process.stdin.close()
            self.process.stdout.close()
            self.process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()
        self.process = None


class Reader:
    """Several helper processes that share the pictures. Use it in a `with` block, which ends them.

    Processes of its own have three advantages: the library may live in another Python, several pictures are
    read at once, and a crash of the library does not take the whole tool down."""

    def __init__(self, engine: str, languages: list[Language], workers: int | None):
        self.name = engine
        self.command = _command_for(engine, languages)
        self.count = workers
        self.workers: list[Worker] = []

    def read(self, pictures: list[np.ndarray]) -> list[list[Reading]]:
        """The processes start with the first pictures, because their size decides how many fit in memory."""
        if not pictures:
            return []
        if not self.workers:
            self.workers = [Worker(self.command) for _ in range(self.count or self._best_count(pictures))]
        idle: queue.SimpleQueue[Worker] = queue.SimpleQueue()
        for worker in self.workers:
            idle.put(worker)

        def read_one(picture: np.ndarray) -> list[Reading]:
            worker = idle.get()
            try:
                return worker.ask(np.ascontiguousarray(picture))
            finally:
                idle.put(worker)

        with ThreadPoolExecutor(len(self.workers)) as pool:
            return list(pool.map(read_one, pictures))

    def _best_count(self, pictures: list[np.ndarray]) -> int:
        """As many processes as memory allows; PaddleOCR needs more for larger pictures."""
        if self.name == "vision":
            return min(VISION_WORKERS, os.cpu_count() or 1)
        fixed, per_million = PADDLE_GB
        height, width = max((picture.shape[:2] for picture in pictures), key=lambda size: size[0] * size[1])
        reduction = min(1.0, PADDLE_SIDE / max(height, width))
        return safe_workers(fixed + per_million * height * width * reduction ** 2 / 1e6)

    def certainty(self, confidence: float) -> float:
        """Confidence on a scale common to both readers: 1 = certain, 0 or less = often wrong."""
        floor = UNSURE_BELOW[self.name]
        return (confidence - floor) / (1 - floor)

    def is_sure(self, confidence: float) -> bool:
        return self.certainty(confidence) >= 0

    def close(self) -> None:
        for worker in self.workers:
            worker.stop()
        self.workers = []

    def __enter__(self) -> "Reader":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _command_for(engine: str, languages: list[Language]) -> list[str]:
    """How to start a helper process that reads these languages."""
    # Every model reads English as well, so English counts only when it is alone.
    others = [lang for lang in languages if lang.code != "en"] or languages
    if engine == "vision":
        # With a list, Vision reads only the script of the first language; a mixture it recognises by itself.
        codes = dict.fromkeys(lang.ocr["vision"] for lang in [*others, *languages])
        one_script = len({lang.script for lang in others}) == 1
        return [_vision_program(), "read", ",".join(codes) if one_script else "auto"]
    models = {"East Asian" if lang.script in EAST_ASIAN else lang.script: lang.ocr["paddle"]
              for lang in others}                           # one PaddleOCR model for each script
    codes = list(models.values()) or ["ch"]                 # unknown language: this model reads the most
    return [_paddle_python(), str(Path(__file__).resolve()), "--serve", ",".join(codes)]


# ---------------------------------------------------------------- Vision (macOS)

def _problem_with_vision(languages: list[Language]) -> str:
    if SYSTEM != "Darwin":
        return "only on macOS"
    try:
        known = _vision_languages()
    except ReaderError as problem:
        return str(problem)
    too_new = [lang.name for lang in languages if lang.ocr.get("vision", "") not in ("", *known)]
    return f"this version of macOS does not know {', '.join(too_new)}" if too_new else ""


@functools.lru_cache(maxsize=None)
def _vision_languages() -> list[str]:
    return subprocess.run([_vision_program(), "languages"], capture_output=True, text=True).stdout.split()


@functools.lru_cache(maxsize=None)
def _vision_program() -> str:
    """The compiled ocr_macos.swift. The fingerprint in its name makes every change compile it anew."""
    source = Path(__file__).with_name("ocr_macos.swift")
    fingerprint = hashlib.sha1(source.read_bytes()).hexdigest()[:10]
    program = cache_dir("video-skills") / f"ocr_macos_{fingerprint}"
    if program.exists():
        return str(program)
    if not command_line_tools():
        raise ReaderError("needs the Swift compiler: xcode-select --install")
    temporary = program.with_name(f"{program.name}.{os.getpid()}")
    command = ["swiftc", "-O", "-o", str(temporary), str(source)]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise ReaderError(f"{source.name} does not compile: {result.stderr.strip()[-600:]}")
    os.replace(temporary, program)
    return str(program)


# ---------------------------------------------------------------- PaddleOCR (a Python library)

@functools.lru_cache(maxsize=None)
def _paddle_python() -> str | None:
    """The Python that has the library; it may be a different one than the Python running this script."""
    return python_with("paddleocr", ("paddleocr",))


def _problem_with_paddle() -> str:
    return "" if _paddle_python() else "not installed"


def serve(codes: list[str]) -> None:
    """The work of one helper process: answers every picture from standard input with one line of JSON."""
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)                                           # what the libraries print is not an answer
    models = [_paddle_model(code) for code in codes]
    # PaddleOCR crashes while Python closes it, and the system may report that; so the process ends at once.
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    signal.signal(signal.SIGINT, signal.SIG_IGN)            # after Ctrl-C the main program closes the input
    while header := sys.stdin.buffer.readline():
        width, height, channels = map(int, header.split())
        pixels = np.frombuffer(sys.stdin.buffer.read(width * height * channels), np.uint8)
        picture = pixels.reshape(height, width, channels)
        blue_green_red = np.repeat(picture, 3, axis=2) if channels == 1 else picture[..., ::-1]
        texts = [text for read in models for text in read(np.ascontiguousarray(blue_green_red))]
        if len(models) > 1:
            texts = _keep_surer(texts)
        answers.write(json.dumps(texts, ensure_ascii=False) + "\n")
    answers.flush()
    os._exit(0)


def _paddle_model(code: str) -> Callable[[np.ndarray], list]:
    from paddleocr import PaddleOCR
    version = importlib.metadata.version("paddleocr")
    if int(version.split(".")[0]) < 3:
        sys.exit(f"PaddleOCR {version} is too old, version 3 is needed: python3 -m pip install -U paddleocr")
    # The document preprocessor straightens photographed pages; it distorts a narrow strip with a subtitle.
    model = PaddleOCR(lang=code, use_doc_orientation_classify=False, use_doc_unwarping=False,
                      use_textline_orientation=False,
                      text_det_limit_side_len=PADDLE_SIDE, text_det_limit_type="max")

    def read(picture: np.ndarray) -> list:
        page = model.predict(picture)[0]
        return [[text, float(score), *map(float, box)]
                for text, score, box in zip(page["rec_texts"], page["rec_scores"], page["rec_boxes"])]
    return read


def _keep_surer(texts: list[list]) -> list[list]:
    """When several models read the same picture: at every place only the reading of the surest one."""
    kept: list[list] = []
    for text in sorted(texts, key=lambda text: -text[1]):
        x, y = (text[2] + text[4]) / 2, (text[3] + text[5]) / 2
        if not any(left < x < right and top < y < bottom for _, _, left, top, right, bottom in kept):
            kept.append(text)
    return kept


# ---------------------------------------------------------------- command line

def list_readers(languages: list[Language]) -> int:
    names = ", ".join(lang.name for lang in languages)
    print(f"Text readers{f' for {names}' if names else ''}, best first:")
    problems = {engine: problem_with(engine, languages) for engine in ENGINES}
    for engine, problem in problems.items():
        print(f"  {'–' if problem else '✓'} {engine:<10} {problem or 'works'}")
    return 0 if "" in problems.values() else 1


def _open_picture(path: str) -> np.ndarray:
    from PIL import Image
    if not Path(path).is_file():
        fail(f"No such file: {path}")
    try:
        return np.asarray(Image.open(path).convert("RGB"))
    except OSError:
        fail(f"Not a picture, or a damaged one: {path}")


def show_pictures(paths: list[str], languages: list[Language], engine: str) -> int:
    pictures = [_open_picture(path) for path in paths]
    with reader(languages, engine) as ocr:
        for path, texts in zip(paths, ocr.read(pictures)):
            print(f"{path} (read by {ocr.name}){'' if texts else ': no text'}")
            for t in texts:
                print(f"  {t.confidence:.2f} | {t.x0:.0f},{t.y0:.0f},{t.x1:.0f},{t.y1:.0f} | {t.text}")
    return 0


def main() -> int:
    if sys.argv[1:2] == ["--serve"]:                        # started by Reader, not by a person
        serve(sys.argv[2].split(","))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pictures", nargs="*", metavar="PICTURE")
    ap.add_argument("--lang", help="languages in the picture, separated by commas, e.g. ja,en")
    ap.add_argument("--engine", default="auto", choices=("auto", *ENGINES), help="text reader")
    ap.add_argument("--list", action="store_true", help="show which readers work and know the languages")
    options = ap.parse_args()
    languages = [language(code) for code in options.lang.split(",")] if options.lang else []
    if options.list:
        return list_readers(languages)
    if not options.pictures:
        ap.error("give a picture or --list")
    try:
        return show_pictures(options.pictures, languages, options.engine)
    except ReaderError as problem:
        fail(f"The text reader stopped: {problem}")


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
