"""script.py -- reading script.txt, the text of the voice-over.

  == S05 {voice=anna} at the station       a scene: one recording; in braces, optionally, its own settings
  50-51 | So you want to join us?          subtitle lines | what the voice says
  +52 | [calm] Think it over.              "+": the same person goes on, without a pause in the recording; [tone]
                                           where the mood changes
  53@217.5 | Join... you?                  "@": own start time (217.5 or 3:37.5) instead of that of line 53
  - 54 | shout                             a line the voice does not read, and why
  x 55 | What is going on?                 stays in the recording but not in the film, see below
  # note

A sentence the voice got wrong does not need a new recording of the whole scene: put "x" before it and write
the sentence again, in other words, as a short scene of its own next to it (== S05a). The text sent for the
old scene stays the same, so its recording is still valid.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field

from common.languages import NOT_AT_LINE_END, SCRIPTS_WITHOUT_SPACES, script_of
from common.media import clock, parse_time
from common.subtitles import Subtitle, read_subtitles
from common.system import fail

from .project import Project, command

TAG = re.compile(r"\[[^\[\]]*\]")                               # [calm], [in pain], [pause]
# Tones that voices follow dependably. Another word may do nothing, or be read aloud
DEPENDABLE_TAGS = {
    "pause", "calm", "gently", "warmly", "cheerful", "amused", "excited", "curious", "surprised", "proud",
    "solemn", "relieved", "worried", "nervous", "cautiously", "sad", "tired", "weakly", "bored", "in pain",
    "fearful", "pleading", "apologetic", "desperate", "frustrated", "angry", "urgent", "determined",
    "commanding", "shouting", "coldly", "menacing", "sarcastic", "mockingly", "whispers"}
LINES = r"(?P<first>\d+)(?:\s*-\s*(?P<last>\d+))?\s*"
SCENE = re.compile(r"^==\s*(?P<name>[^\s{}=]+)\s*(?:\{(?P<options>[^{}]*)\})?\s*(?P<about>.*?)[\s=]*$")
SENTENCE = re.compile(rf"^(?P<x>x\s+)?(?P<plus>\+)?\s*{LINES}(?:@\s*(?P<time>[\d:.]+))?\s*\|\s*(?P<text>.+)$")
UNREAD = re.compile(rf"^-\s*{LINES}(?:\|\s*(?P<reason>.*))?$")
LONG_AGO = -60.0                                                # before the film: nobody has spoken yet
ON_PICTURE = ("title", "card", "sign", "name")                  # kinds of cues that are texts on the picture


@dataclass
class Sentence:
    """One row of the script: what the voice says and where it belongs."""
    first: int                      # subtitle lines it covers
    last: int
    written: str                    # the text as it stands in script.txt, with tone tags
    text: str                       # the same with some words respelled for the voice
    cue: float                      # when the original speaker starts [s]
    quiet_since: float              # when the previous subtitle ends
    goes_on: bool = False           # "+"
    muted: bool = False             # "x"
    vanishes: float | None = None   # when the text on the picture that is read here disappears [s]

    @property
    def lines(self) -> str:
        return f"{self.first}-{self.last}" if self.last > self.first else str(self.first)


@dataclass
class Scene:
    """A part of the script recorded as a whole."""
    name: str
    about: str = ""
    options: dict[str, str] = field(default_factory=dict)       # voice, model or voice settings of this scene
    sentences: list[Sentence] = field(default_factory=list)


@dataclass
class Script:
    """The whole script and the subtitles its line numbers refer to."""
    subtitles: list[Subtitle]
    scenes: list[Scene]
    unread: dict[int, str]                                      # line -> why the voice does not read it

    @property
    def sentences(self) -> list[Sentence]:
        return [sentence for scene in self.scenes for sentence in scene.sentences]

    def problems(self) -> list[str]:
        """Every line has to be read once, or be marked as not read. Lines of an "x" row may be read again."""
        times_read, muted = Counter(), set()
        for sentence in self.sentences:
            numbers = range(sentence.first, sentence.last + 1)
            if sentence.muted:
                muted.update(numbers)
            else:
                times_read.update(numbers)
        used = times_read.keys() | self.unread.keys() | muted
        names = Counter(scene.name for scene in self.scenes)
        checks = (
            ("lines missing from the script (read them, or add \"- number | reason\")",
             [number for number in range(1, len(self.subtitles) + 1) if number not in used]),
            ("lines read more than once", [number for number, count in times_read.items() if count > 1]),
            ("lines both read and marked as not read", times_read.keys() & self.unread.keys()),
            ("scene names used more than once", [name for name, count in names.items() if count > 1]),
        )
        return [f"{problem}: {', '.join(map(str, sorted(items)))}" for problem, items in checks if items]


# ---------------------------------------------------------------- the file

def _respelling(pronunciation: dict[str, str]):
    """A function that writes words the way the voice should say them. Only whole words are replaced; scripts
    without spaces show no word limits, so there a word is replaced wherever it stands."""
    rules = []
    for written, said in pronunciation.items():
        before = "" if script_of(written[0]) in SCRIPTS_WITHOUT_SPACES else r"(?<!\w)"
        after = "" if script_of(written[-1]) in SCRIPTS_WITHOUT_SPACES else r"(?!\w)"
        rules.append((re.compile(before + re.escape(written) + after), said))

    def respell(text: str) -> str:
        for pattern, said in rules:
            text = pattern.sub(lambda _: said, text)
        return text
    return respell


def _options(text: str | None) -> dict[str, str]:
    """"voice=anna, stability=0.5" -> {"voice": "anna", "stability": "0.5"}."""
    pairs = (part.partition("=") for part in re.split(r"[,;]", text or "") if part.strip())
    return {name.strip(): value.strip() for name, _, value in pairs}


def _texts_on_picture(project: Project) -> set[int]:
    """Numbers of the lines that are titles, cards and signs, as far as cues.json is known."""
    if not project.cues or not project.cues.is_file():
        return set()
    cues = json.loads(project.cues.read_text(encoding="utf-8"))["cues"]
    return {cue["n"] for cue in cues if cue["kind"] in ON_PICTURE}


def _sentence(match: re.Match, subtitles: list[Subtitle], respell, on_picture: set[int]) -> Sentence | None:
    """A row with a sentence; None if it has no words or names lines the subtitles do not have."""
    first, last = int(match["first"]), int(match["last"] or match["first"])
    written = match["text"].strip()
    if not 1 <= first <= last <= len(subtitles) or not tokens(written):
        return None
    is_shown = on_picture.issuperset(range(first, last + 1))
    return Sentence(first, last, written, respell(written),
                    cue=parse_time(match["time"]) if match["time"] else subtitles[first - 1].start,
                    quiet_since=subtitles[first - 2].end if first > 1 else LONG_AGO,
                    goes_on=bool(match["plus"]), muted=bool(match["x"]),
                    vanishes=subtitles[last - 1].end if is_shown else None)


def read_script(project: Project) -> Script:
    """script.txt with times from the subtitles. Rows that cannot be understood stop the work with a list."""
    if not project.script_file.is_file():
        fail(f"No script: {project.script_file}\nCreate it with: {command('new', project.folder)} ...")
    subtitles = read_subtitles(project.need(project.subtitles, "subtitles"))
    respell, on_picture = _respelling(project.settings.pronunciation), _texts_on_picture(project)
    script, mistakes = Script(subtitles, [], {}), []
    for number, row in enumerate(project.script_file.read_text(encoding="utf-8-sig").splitlines(), 1):
        row = row.strip()
        if not row or row.startswith("#"):
            continue
        if match := SCENE.match(row):
            script.scenes.append(Scene(match["name"], match["about"], _options(match["options"])))
        elif match := UNREAD.match(row):
            for line in range(int(match["first"]), int(match["last"] or match["first"]) + 1):
                script.unread[line] = match["reason"] or ""
        elif script.scenes and (match := SENTENCE.match(row)) and (
                sentence := _sentence(match, subtitles, respell, on_picture)):
            script.scenes[-1].sentences.append(sentence)
        else:
            mistakes.append(f"  row {number}: {row[:80]}")
    if mistakes:
        fail(f"{project.script_file}: rows that cannot be understood, have no words, or name a line the "
             f"subtitles (1-{len(subtitles)}) do not have:\n" + "\n".join(mistakes))
    script.scenes = [scene for scene in script.scenes if scene.sentences]
    if not script.scenes:
        fail(f"{project.script_file} has no sentences to read")
    return script


# ---------------------------------------------------------------- text and its parts

def spoken(text: str) -> str:
    """The words alone, without tone tags."""
    return " ".join(TAG.sub(" ", text).split())


def tokens(text: str) -> list[str]:
    """The parts of a text that get their own time."""
    return [text[start:end] for start, end in token_spans(text)]


def token_spans(text: str) -> list[tuple[int, int]]:
    """Positions of the parts of a text that get their own time: words, or single characters in scripts
    without spaces. Punctuation belongs to the word next to it; tone tags are left out."""
    text = TAG.sub(lambda tag: " " * len(tag[0]), text)
    spans: list[list[int]] = []
    inside = has_letter = after_single = False                  # state of the part that is being read
    for i, character in enumerate(text):
        if character.isspace():
            inside = False
            continue
        letter = character.isalnum()
        single = letter and script_of(character) in SCRIPTS_WITHOUT_SPACES
        starts_new = has_letter and (single or (letter and after_single) or character in NOT_AT_LINE_END)
        if inside and not starts_new:
            spans[-1][1] = i + 1
        else:
            spans.append([i, i + 1])
            has_letter = False
        inside, has_letter = True, has_letter or letter
        after_single = single if letter else after_single
    return _without_lone_punctuation(text, spans)


def _without_lone_punctuation(text: str, spans: list[list[int]]) -> list[tuple[int, int]]:
    """A dash between spaces is not a word: it joins the word before it, or the next one at the beginning."""
    result: list[tuple[int, int]] = []
    waiting = None                                              # start of punctuation before the first word
    for start, end in spans:
        if any(character.isalnum() for character in text[start:end]):
            result.append((start if waiting is None else waiting, end))
            waiting = None
        elif result:
            result[-1] = (result[-1][0], end)
        elif waiting is None:
            waiting = start
    return result


def label(sentence: Sentence, width: int = 70) -> str:
    """How messages name a sentence: #12 at 1:23.4 "text"."""
    text = spoken(sentence.written)
    short = text if len(text) <= width else text[:width].rstrip() + "..."
    return f"#{sentence.lines} at {clock(sentence.cue, 1)} \"{short}\""
