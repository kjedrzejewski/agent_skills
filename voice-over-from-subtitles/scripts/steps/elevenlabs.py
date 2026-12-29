"""elevenlabs.py -- the voice: text to speech by ElevenLabs, with the time of every character.

  Take          one recording to be made
  ElevenLabs    check() stops with a message when it cannot work, speak() makes one recording
  timed_words   words with their times from smaller or larger pieces of a text
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from common.system import fail

from .project import Project, counted
from .script import Scene, token_spans

ATTEMPTS = 5                # how often a request is sent when the service is busy or the line breaks
WAIT = 4.0                  # [s] before the second attempt; 8 s before the third, 12 s before the fourth...
REQUEST_LIMIT = 300         # [s] without a single byte from the service
# settings a scene may have in braces, besides voice and model
OPTIONS = ("stability", "similarity_boost", "style", "use_speaker_boost", "speed")
# these models do not accept language_code: the first ones, and turbo and flash before version 2.5
WITHOUT_LANGUAGE = re.compile(r"_v1$|_multilingual_v2$|_(turbo|flash)_v2$")
ADVICE = {401: "Check the key in ELEVENLABS_API_KEY and that it may be used for text to speech.",
          402: "This voice or this amount of text needs a higher plan or more credits.",
          404: "Check the identifier of the voice and the name of the model.",
          422: "Check model, voice_settings and language in voice_over.json."}


@dataclass
class Take:
    """One recording to be made: a whole scene."""
    scene: Scene
    text: str                       # exactly what the voice gets
    voice: str
    model: str
    settings: dict
    key: str                        # name of the recording, see recording.py

    @property
    def name(self) -> str:
        return self.scene.name


@dataclass
class Speech:
    """What the service returns."""
    sound: bytes                            # MP3
    words: list[list] | None                # [word, start, end]
    cost: float                             # in credits


class RecordingError(Exception):
    """A recording that could not be made. `for_all`: the other ones would fail in the same way."""

    def __init__(self, message: str, for_all: bool = False):
        super().__init__(message)
        self.for_all = for_all


class Refusal(RecordingError):
    """The service does not want to speak this text because of its content rules."""


# ---------------------------------------------------------------- the service

class ElevenLabs:
    """https://elevenlabs.io, text to speech with timestamps."""

    def __init__(self, project: Project):
        self.language = project.language.code.split("-")[0]
        self.address = os.environ.get("ELEVENLABS_BASE_URL", "https://api.elevenlabs.io").rstrip("/")
        self.key = os.environ.get("ELEVENLABS_API_KEY", "") or self._key_from_file()

    @staticmethod
    def _key_from_file() -> str:
        """The key can also lie in a file; the variable then holds only its name."""
        file = Path(os.environ.get("ELEVENLABS_API_KEY_FILE", ""))
        return file.read_text(encoding="utf-8").strip() if file.is_file() else ""

    def check(self) -> None:
        if not self.key:
            fail("No key for ElevenLabs. Create one at elevenlabs.io that may be used for text to speech.\n"
                 "Put it in the variable ELEVENLABS_API_KEY, or in a file named in ELEVENLABS_API_KEY_FILE.")

    def speak(self, take: Take, stop: threading.Event) -> Speech:
        """One recording. When the service is busy or the line breaks, the request is repeated after a while;
        after any other error it would fail again, so the error is reported."""
        body = {"text": take.text, "model_id": take.model, "voice_settings": take.settings}
        if not WITHOUT_LANGUAGE.search(take.model):
            body["language_code"] = self.language
        voice = urllib.parse.quote(take.voice, safe="")
        address = f"{self.address}/v1/text-to-speech/{voice}/with-timestamps?output_format=mp3_44100_128"
        headers = {"xi-api-key": self.key, "Content-Type": "application/json"}
        for attempt in range(1, ATTEMPTS + 1):
            request = urllib.request.Request(address, data=json.dumps(body).encode(), headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=REQUEST_LIMIT) as reply:
                    content = json.loads(reply.read())
                    cost = float(reply.headers.get("character-cost") or 0)
                return Speech(base64.b64decode(content["audio_base64"]),
                              self._words(content.get("alignment") or {}), cost)
            except urllib.error.HTTPError as error:
                message = error.read().decode("utf-8", "replace")
                if error.code != 429 and error.code < 500:
                    raise self._explained(take, error.code, message) from None
                trouble = f"{self._sentence(message)} (HTTP {error.code})"
            except (OSError, http.client.HTTPException) as error:
                trouble = str(error) or type(error).__name__
            if attempt < ATTEMPTS and stop.wait(WAIT * attempt):
                break
        raise RecordingError(f"{take.name}: no recording after {counted(attempt, 'attempt')}: {trouble}")

    def _explained(self, take: Take, code: int, message: str) -> RecordingError:
        """A refusal concerns one text; a wrong key, voice or setting would stop all the others too."""
        said = self._sentence(message)
        if re.search(r"violat|moderat|policy|policies|prohibited", message, re.I):
            return Refusal(f"{take.name}: {said}")
        hint = "The account has too few credits left." if "quota" in message else ADVICE.get(code, "")
        return RecordingError(f"{take.name}: {said} (HTTP {code})\n  {hint}".rstrip(), for_all=True)

    @staticmethod
    def _sentence(reply: str) -> str:
        """What an error reply says to people: {"detail": {"status": ..., "message": "this"}}."""
        try:
            return str(json.loads(reply)["detail"]["message"])
        except (ValueError, KeyError, TypeError):
            return reply[:300]

    @staticmethod
    def _words(alignment: dict) -> list[list] | None:
        return timed_words(zip(alignment["characters"], alignment["character_start_times_seconds"],
                               alignment["character_end_times_seconds"])) if alignment else None


def timed_words(pieces: Iterable[tuple[str, float, float]]) -> list[list]:
    """Words with their times, [word, start, end], from smaller or larger pieces of a text: characters, or
    words together with the spaces between them. Tone tags are left out."""
    characters = [(character, start, end) for piece, start, end in pieces for character in piece]
    text = "".join(character for character, _, _ in characters)
    return [[text[a:b], round(characters[a][1], 3), round(characters[b - 1][2], 3)]
            for a, b in token_spans(text)]
