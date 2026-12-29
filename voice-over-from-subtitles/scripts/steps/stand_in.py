"""stand_in.py -- answers like the ElevenLabs service, but on this computer and at no cost.

  with stand_in(language="fr") as requests:       voice_over.py now records here; `requests` counts the calls

Not a voice for films: it only serves the self test and makes the files of the example tasks. It speaks with a
voice of macOS; elsewhere every word is a tone of the right length. The answer has the same form as that of
the service: sound, and the time of every character.
"""
from __future__ import annotations

import base64
import json
import os
import re
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from common.media import run
from common.sample import RATE, speak, tone, voices, write_wav

from .script import token_spans
from .sound import RATE as MEASURED_RATE, samples, words_of_sentence

BETWEEN_SENTENCES = 0.7                 # [s] of silence
SECONDS_PER_LETTER = 0.06               # of a word that is only a tone
SENTENCE = re.compile(r"[^.?!…]+[.?!…]*\s*")
CREDITS_PER_CHARACTER = 0.4


def _spoken_sentence(text: str, voice: str | None, folder: Path) -> tuple[np.ndarray, list[tuple[float, float]]]:
    """Sound of one sentence and the times of its words."""
    parts = [text[a:b] for a, b in token_spans(text)]
    if voice:
        sound = speak(text, voice)
        timed = words_of_sentence(samples(write_wav(folder / "sentence.wav", sound)), parts)
        return sound, [(start, end) for _, start, end in timed]
    pieces, times, now = [], [], 0.0
    for part in parts:
        length = SECONDS_PER_LETTER * (1 + len(part))
        pieces += [tone(length, pitch=440), np.zeros(int(0.04 * RATE), np.float32)]
        times.append((now, now + length))
        now += length + 0.04
    return np.concatenate(pieces), times


def answer(text: str, voice: str | None) -> dict:
    """What the service would send for this text."""
    starts, ends = np.zeros(len(text)), np.zeros(len(text))
    sounds, now = [], 0.0
    readable = re.sub(r"\[[^\[\]]*\]", lambda tag: " " * len(tag[0]), text)         # tags are not spoken
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        for match in SENTENCE.finditer(readable):
            spans = token_spans(match[0])
            if spans:
                sound, times = _spoken_sentence(match[0], voice, folder)
                for (a, b), (start, end) in zip(spans, times):
                    steps = now + np.linspace(start, end, b - a + 1)
                    starts[match.start() + a:match.start() + b] = steps[:-1]
                    ends[match.start() + a:match.start() + b] = steps[1:]
                sounds += [sound, np.zeros(int(BETWEEN_SENTENCES * RATE), np.float32)]
                now += len(sound) / RATE + BETWEEN_SENTENCES
        encoded = run(["ffmpeg", "-v", "error", "-i", write_wav(folder / "all.wav", np.concatenate(sounds)),
                       "-ar", MEASURED_RATE, "-c:a", "flac", "-f", "flac", "-"]).stdout
    quiet = ends == 0                                       # spaces and tags: at the end of what was before
    ends[quiet] = np.maximum.accumulate(ends)[quiet]
    starts[quiet] = ends[quiet]
    return {"audio_base64": base64.b64encode(encoded).decode(),
            "alignment": {"characters": list(text), "character_start_times_seconds": starts.round(3).tolist(),
                          "character_end_times_seconds": ends.round(3).tolist()}}


@contextmanager
def stand_in(language: str) -> Iterator[list[str]]:
    """While this is open, programs started from here find the stand-in instead of the service."""
    voice = next(iter(voices(language)), None)
    requests: list[str] = []

    class Service(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            text = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["text"]
            requests.append(text)
            content = json.dumps(answer(text, voice)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("character-cost", str(round(CREDITS_PER_CHARACTER * len(text))))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *_arguments) -> None:
            """No line for every request."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Service)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    replaced = {"ELEVENLABS_BASE_URL": f"http://127.0.0.1:{server.server_port}", "ELEVENLABS_API_KEY": "stand-in"}
    before = {name: os.environ.get(name) for name in replaced}
    os.environ.update(replaced)
    try:
        yield requests
    finally:
        server.shutdown()
        for name, value in before.items():
            if value is None:
                del os.environ[name]
            else:
                os.environ[name] = value
