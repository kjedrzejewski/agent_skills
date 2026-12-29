"""speech.py -- speech to text with openai-whisper, on an NVIDIA card, an Apple chip or the processor.

  use_whisper()                              go on in the Python that has openai-whisper
  largest_model()                            the largest model that fits into free memory
  first_sentence(lang)                       a prompt that makes Whisper write in the right script
  Listener(model)                            the program with its model loaded; the first use downloads it
  listener.listen(samples, language="ja")    -> ([Segment…], language); every segment has its words
"""
from __future__ import annotations

import sys
import types
from dataclasses import dataclass, field
from typing import Callable

from .languages import Language, words as words_in
from .requirements import speech_to_text
from .system import fail, memory_gb, rerun_with

RATE = 16000                # samples per second that Whisper works with
DEFAULT_MODEL = "large-v3"  # the fewest mistakes
MODELS = (("large-v3", 12), ("turbo", 6), ("medium", 5), ("small", 2), ("base", 0))     # memory it needs [GB]
# A patient listener tries again, with more and more freedom, as long as its answer looks wrong to itself:
TEMPERATURES = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
UNLIKELY = -1.0             # the average logarithm of the probability of its words is below this, or
REPETITIVE = 2.4            # the text can be compressed more than so many times (both limits are Whisper's)
GUESS = "the program was only guessing"
# Whisper writes Chinese in either script; a first sentence in the right one decides which
FIRST_SENTENCES = {"Hans": "以下是普通话的句子。", "Hant": "以下是普通話的句子。"}

OnProgress = Callable[[float], None]        # called with the number of seconds done


@dataclass
class Word:
    text: str               # as Whisper gives it: with the space before it and the punctuation after it
    start: float
    end: float
    confidence: float


@dataclass
class Segment:
    """A sentence or a part of one. Times are seconds from the first sample."""
    start: float
    end: float
    text: str
    confidence: float       # 0…1, average over the words
    words: list[Word] = field(default_factory=list)
    suspicious: str = ""    # why this was probably never said; empty = believable


# ---------------------------------------------------------------- before the start

def use_whisper() -> None:
    """If Whisper belongs to another Python, the whole script continues there and this does not return."""
    rerun_with("whisper", ("whisper",), f"Install openai-whisper: {speech_to_text().install}")


def largest_model() -> str:
    """The most accurate model for which there is enough free memory."""
    free = memory_gb()[1]
    return next(name for name, needed in MODELS if free >= needed)


def first_sentence(lang: Language) -> str:
    """What Whisper should believe to have heard before; empty where nothing has to be decided."""
    return FIRST_SENTENCES.get(lang.script, "")


# ---------------------------------------------------------------- listening

class _Bar:
    """Stands in for the progress bar inside Whisper, so that a long stretch also reports how far it is."""
    report: OnProgress = staticmethod(lambda seconds: None)

    def __init__(self, *_arguments, **_options):
        self.frames = 0

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        return None

    def update(self, frames: int) -> None:
        self.frames += frames
        _Bar.report(self.frames / 100)                      # Whisper counts in hundredths of a second


class Listener:
    """openai-whisper with a loaded model."""

    def __init__(self, model: str, device: str = "auto", beam: int = 0):
        """`beam`: how many versions of a sentence are followed at the same time; 0 = a good value."""
        import torch
        import whisper
        if not hasattr(whisper, "load_model"):
            fail("The installed package \"whisper\" is a different program; openai-whisper is needed")
        ready = {"cuda": torch.cuda.is_available(), "mps": torch.backends.mps.is_available(), "cpu": True}
        usable = [name for name, works in ready.items() if works]
        if device == "auto":
            device = usable[0]
        elif device not in usable:
            fail(f"Whisper cannot use \"{device}\" here; possible: {', '.join(usable)}")
        try:
            self.model = whisper.load_model(model, device="cpu" if device == "mps" else device)
            if device == "mps":
                _move_to_apple_chip(whisper, self.model)
        except (RuntimeError, ValueError, OSError) as problem:
            fail(f"openai-whisper could not load the model \"{model}\": {explained(problem)}")
        self.languages = list(whisper.tokenizer.LANGUAGES)[:self.model.num_languages]    # of this model
        self.device = device
        self.beam = beam or (2 if device == "mps" else 5)   # there every further beam costs most of the speed
        sys.modules["whisper.transcribe"].tqdm = types.SimpleNamespace(tqdm=_Bar)

    def listen(self, samples, language: str | None = None, prompt: str = "", patient: bool = True,
               on_progress: OnProgress = lambda seconds: None) -> tuple[list[Segment], str]:
        """Segments with their words, and the language (recognised, if none is given).

        The text heard before is not used as a hint: with it, a sentence is sometimes repeated for minutes."""
        import numpy as np
        import torch
        if language and language not in self.languages:
            fail(f"This Whisper model does not know the language \"{language}\". "
                 f"It knows: {', '.join(self.languages)}")
        _Bar.report = on_progress
        torch.manual_seed(0)                                # the same sound gives the same text every time
        result = self.model.transcribe(
            np.array(samples), language=language, initial_prompt=prompt or None, word_timestamps=True,
            condition_on_previous_text=False, temperature=TEMPERATURES if patient else 0.0,
            beam_size=self.beam, best_of=self.beam, fp16=self.device != "cpu")
        segments = [_segment(part) for part in result["segments"]]
        return [segment for segment in segments if words_in(segment.text)], result["language"]


def _segment(part: dict) -> Segment:
    """A segment from the values that Whisper reports about its own answer."""
    words = [Word(w["word"], float(w["start"]), float(w["end"]), float(w["probability"]))
             for w in part.get("words", [])]
    likelihood = part["avg_logprob"]
    confidence = sum(word.confidence for word in words) / len(words) if words else 2.718 ** likelihood
    doubt = GUESS if likelihood < UNLIKELY or part["compression_ratio"] > REPETITIVE else ""
    return Segment(float(part["start"]), float(part["end"]), part["text"].strip(), confidence, words, doubt)


def _move_to_apple_chip(whisper, model) -> None:
    """Three things that the graphics part of an Apple chip cannot do are avoided or left to the processor."""
    heads = model.alignment_heads                           # 1. sparse tables, in older versions
    del model.alignment_heads
    model.to("mps")
    model.alignment_heads = heads
    whisper.model.MultiHeadAttention.use_sdpa = False       # 2. the fast attention may give "not a number"
    whisper.timing.dtw = (                                  # 3. numbers with 64 bits
        lambda costs: whisper.timing.dtw_cpu(costs.cpu().double().numpy()))


def explained(problem: Exception) -> str:
    """The message of an error, with advice for the most common one."""
    advice = ("\nThe graphics card has too little memory for this model: use --model turbo, medium or small, "
              "or --device cpu.") if "out of memory" in str(problem) else ""
    return f"{problem}{advice}"
