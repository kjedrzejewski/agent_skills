"""cutting.py -- cutting a recording into sentences and finding the pauses inside them.

  Clip             one sentence: where it lies in the recording, its words and pauses, its place in the film
  Pause            a silence inside a sentence, which may be shortened or stretched
  cut_recording    a recording -> its clips
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from common.subtitles import Subtitle
from common.system import fail

from .elevenlabs import Take
from .project import Timing
from .script import Sentence, label, spoken, tokens
from .sound import BREATH, FRAME, RATE, levels, silence_level, silences

EDGE = 0.06                 # [s] a cut may reach this far into the words around it: times are not exact
KEEP_BEFORE, KEEP_AFTER = 3, 9          # frames kept around the sound: soft beginnings and ends must survive
PAUSE_ON_SCREEN = 0.4       # [s] a speaker silent for this long between two subtitles has made a pause
CLOSE_ENOUGH = 0.2          # how far apart pauses of speaker and voice may lie, as a part of the text

STOPS, DASHES, COMMAS = ".?!…。？！؟।", "—–", ",;:，、；：،؛"
QUOTES = "”\"'’»“」』)）"


@dataclass
class Pause:
    """Silence inside a sentence. It can change its length without anyone noticing."""
    at: float                           # where it begins, from the start of the clip [s]
    length: float                       # as recorded
    now: float                          # as used in the film
    resumes: float | None = None        # when the person on screen goes on after a pause in the same place
    longest: float = 0.0                # how far it may be stretched to meet that moment

    @property
    def middle(self) -> float:
        return self.at + self.length / 2

    @property
    def divide(self) -> float:
        """What starts after this moment belongs after the pause. It is a little before the middle, because
        words tend to be reported too early."""
        return self.middle - 0.05


@dataclass
class Clip:
    """One sentence cut out of a recording, and its place in the film."""
    sentence: Sentence
    length: float                       # as recorded [s]
    scene: str = ""
    recording: str = ""                                 # file name
    cut: tuple[float, float] = (0.0, 0.0)               # its place in the recording [s]
    words: list[list] = field(default_factory=list)     # [word, start, end] from the start of the clip
    pauses: list[Pause] = field(default_factory=list)
    start: float = 0.0                  # in the film [s]
    tempo: float = 1.0
    early: float = 0.0                  # how much sooner than usual it starts
    pushed: bool = False                # it has to wait for the end of the sentence before it
    loudness: float | None = None       # of its speech, without the silences [dB]

    @property
    def end(self) -> float:
        return self.start + (self.length + sum(p.now - p.length for p in self.pauses)) / self.tempo

    @property
    def delay(self) -> float:
        """Time between the original speaker and the voice."""
        return self.start - self.sentence.cue

    def in_film(self, moment: float) -> float:
        """When a moment of the clip is heard in the film: with changed pauses, at its tempo."""
        moved = sum(pause.now - pause.length for pause in self.pauses if moment >= pause.divide)
        return min(self.end, max(self.start, self.start + (moment + moved) / self.tempo))

    def silences(self, shortest: float) -> list[tuple[float, float]]:
        """When the voice is silent inside the sentence, in the film."""
        found = [(self.in_film(pause.at), self.in_film(pause.at + pause.length)) for pause in self.pauses]
        return [(start, end) for start, end in found if end - start >= shortest]

    def said_before(self, pause: Pause) -> list[str]:
        return [word for word, start, _ in self.words if start < pause.middle]


# ---------------------------------------------------------------- cutting

def cut_recording(take: Take, recording: dict, sound: np.ndarray, subtitles: list[Subtitle],
                  timing: Timing) -> list[Clip]:
    """Divide a recording into its sentences and trim the silence around each of them."""
    limit = silence_level(levels(sound))
    words = iter(recording["words"])
    sentences = take.scene.sentences
    parts = [[next(words) for _ in tokens(sentence.text)] for sentence in sentences]
    borders = _borders(sound, parts)
    clips = []
    for sentence, said, begin, end in zip(sentences, parts, borders, borders[1:]):
        level = levels(sound[begin:end])
        loud = np.flatnonzero(level > limit)
        if not len(loud):
            fail(f"{take.name}: nothing is heard where this sentence should be: {label(sentence)}\n"
                 f"Listen to recordings/{recording['sound']}; delete it to have it recorded again.")
        first_sound, last_sound = (begin + int(frame) * FRAME for frame in (loud[0], loud[-1] + 1))
        begin = max(begin, first_sound - KEEP_BEFORE * FRAME)
        end = min(end, last_sound + KEEP_AFTER * FRAME)
        offset = begin / RATE
        clip = Clip(sentence, (end - begin) / RATE, take.name, recording["sound"], (offset, end / RATE),
                    [[word, a - offset, b - offset] for word, a, b in said],
                    loudness=float(10 * np.log10((level[loud] ** 2).mean())))
        clip.pauses = _pauses(sound[begin:end], limit, timing)
        _link_pauses(clip, subtitles, timing)
        _fit_words_to_sound(clip, first_sound / RATE - offset, last_sound / RATE - offset)
        clips.append(clip)
    return clips


def _borders(sound: np.ndarray, parts: list[list]) -> list[int]:
    """Where to cut, in samples: at the quietest point between the last word of a sentence and the first word
    of the next one."""
    level = np.convolve(levels(sound), np.ones(5) / 5, "same")
    borders = [0]
    for before, after in zip(parts, parts[1:]):
        first = min(max(0, int((before[-1][2] - EDGE) * 100)), len(level) - 3)
        last = max(int((after[0][1] + EDGE) * 100), first + 3)
        borders.append((first + int(np.argmin(level[first:last]))) * FRAME)
    return [*borders, len(sound)]


# ---------------------------------------------------------------- pauses inside a sentence

def _pauses(sound: np.ndarray, limit: float, timing: Timing) -> list[Pause]:
    """Silences that are long enough to be shortened or stretched."""
    level = levels(sound)
    return [Pause(a / 100, (b - a) / 100, (b - a) / 100)
            for a, b in silences(level, BREATH * limit, shortest=round(timing.pause * 100))
            if a > 4 and b < len(level) - 4]


def _link_pauses(clip: Clip, subtitles: list[Subtitle], timing: Timing) -> None:
    """Find pauses of the voice that match pauses of the person on screen.

    A sentence may cover several subtitles. When the speaker is silent between two of them, and the voice also
    pauses at about the same point of the text, the voice may wait for the speaker there. Only after
    punctuation: a longer pause anywhere else would tear the sentence apart."""
    lines = subtitles[clip.sentence.first - 1:clip.sentence.last]
    sizes = [len(spoken(" ".join(line.text.split()))) for line in lines]
    letters = sum(len(word) for word, _, _ in clip.words)
    for number in range(1, len(lines)):
        if lines[number].start - lines[number - 1].end < PAUSE_ON_SCREEN:
            continue
        share = sum(sizes[:number]) / max(1, sum(sizes))            # of the text, until the speaker pauses
        distances = [(abs(sum(map(len, clip.said_before(pause))) / letters - share), pause)
                     for pause in clip.pauses if pause.resumes is None]
        distance, pause = min(distances, key=lambda pair: pair[0], default=(1.0, None))
        if distance < CLOSE_ENOUGH and (longest := _longest_pause(clip.said_before(pause), timing)):
            pause.resumes, pause.longest = lines[number].start, max(pause.length, longest)


def _longest_pause(said: list[str], timing: Timing) -> float:
    """How long the voice may be silent after these words; 0 where there is no punctuation."""
    mark = said[-1].rstrip(QUOTES)[-1:] if said else ""
    for marks, longest in ((STOPS, timing.stretch_stop), (DASHES, timing.stretch_dash),
                           (COMMAS, timing.stretch_comma)):
        if mark and mark in marks:
            return longest
    return 0.0


def _fit_words_to_sound(clip: Clip, first_sound: float, last_sound: float) -> None:
    """All sound of a clip belongs to its words, so a word next to a silence starts or ends exactly where the
    sound does. Times from a service can be several tenths of a second away from it."""
    starts = [first_sound, *(pause.at + pause.length for pause in clip.pauses)]
    ends = [*(pause.at for pause in clip.pauses), last_sound]
    limits = [*(pause.divide for pause in clip.pauses), float("inf")]
    left = clip.words
    for start, end, limit in zip(starts, ends, limits):         # one stretch of sound after another
        own = [word for word in left if word[1] < limit]
        left = left[len(own):]
        for word in own:
            word[1:] = (min(max(moment, start), end) for moment in word[1:])
        if own:
            own[0][1], own[-1][2] = start, end
