"""listening.py -- the step "listen": speech recognition listens to the recordings, and what it hears is
compared with the script.

A synthetic voice sometimes swallows a sound, reads a word as if it were foreign, or leaves something out.
Recognition makes mistakes too, and in a longer passage it guesses words from the context. So a sentence that
seems different is listened to once more on its own: only what differs both times is likely to be a fault.

Recordings that came without word times get them here.
"""
from __future__ import annotations

import json
import re
from difflib import SequenceMatcher

import numpy as np

from common.languages import SCRIPTS_WITHOUT_SPACES, script_of, words
from common.media import audio, clock
from common.speech import RATE, Listener, first_sentence, largest_model, use_whisper
from common.system import Progress, fail, write_file

from .elevenlabs import Take
from .project import Project, counted
from .recording import chosen, load, save_description, takes
from .script import Scene, Script, Sentence, label, spoken, tokens
from .sound import samples, words_of_scene

BEAM = 2                # clear synthetic speech needs no wider search, which is much slower
AROUND = 0.15           # [s] kept on both sides of a sentence that is cut out for a second look
QUIET = 0.5             # [s] of silence added there: recognition misses words at the very edge

Heard = list[tuple[str, float, float]]          # words with their times [s]; a space before a word is kept


# ---------------------------------------------------------------- comparing

def compare(sentences: list[Sentence], heard: str) -> list[tuple[int, str, str]]:
    """Differences between the script and what was heard: (number of the sentence, written, heard). Compared
    by words, in scripts without spaces by characters. Spaces and apostrophes do not count: "sea side" is
    "seaside". Recognition sometimes loses half a minute at once; then every sentence in it is reported,
    because nobody has heard any of them yet."""
    def comparable(text: str) -> list[str]:
        return words(re.sub("['’]", "", text))

    written = [(word, number) for number, sentence in enumerate(sentences)
               for word in comparable(spoken(sentence.written))]
    found = comparable(heard)
    differences = []
    matcher = SequenceMatcher(None, [word for word, _ in written], found, autojunk=False)
    for kind, a0, a1, b0, b1 in matcher.get_opcodes():
        expected, instead = written[a0:a1], found[b0:b1]
        if kind == "equal" or "".join(word for word, _ in expected) == "".join(instead):
            continue
        touched = dict.fromkeys(number for _, number in expected) or [written[min(a0, len(written) - 1)][1]]
        for number in touched:
            own = [word for word, sentence in expected if sentence == number]
            differences.append((number, _phrase(own), _phrase(instead)))
            instead = []                                        # what was heard counts for the first one only
    return differences


def _phrase(parts: list[str]) -> str:
    """Words with spaces between them, except in scripts that do not use spaces."""
    text = ""
    for part in parts:
        together = text and {script_of(text[-1]), script_of(part[0])} & set(SCRIPTS_WITHOUT_SPACES)
        text += part if together or not text else f" {part}"
    return text


def _text(heard: Heard) -> str:
    return " ".join("".join(word for word, _, _ in heard).split())


# ---------------------------------------------------------------- the step

def accept(project: Project, script: Script, lines: str) -> int:
    """What was heard differently in the sentences with these numbers ("12,30-31") is right after all, for
    example because a name is only spelled in another way. The decision is remembered. It does not touch a
    muted sentence with the same number: that one was wrong."""
    results, wanted = read_results(project), {part.strip().lstrip("#") for part in lines.split(",")}
    found = [item for scene in script.scenes for item in open_differences(results, scene)
             if item["verdict"] == "different" and item["sentence"].split()[0].lstrip("#") in wanted]
    if not found:
        fail(f"Nothing was heard differently in the sentences {lines}. Name them as `listen` shows them.", 2)
    for item in found:
        item["verdict"] = "accepted"
        print(f"accepted: {item['sentence']}: {item['written']} = {item['heard']}")
    write_file(project.listening_file, json.dumps(results, ensure_ascii=False, indent=1) + "\n")
    return 0


def listen(project: Project, script: Script, only: str, model: str, again: bool) -> int:
    """The step "listen". Finished scenes are remembered, so interrupted work goes on where it stopped."""
    results, scenes = read_results(project), chosen(script, only)
    wanted = [take for take in takes(project, script) if take.name in scenes]
    ready = [take for take in wanted if load(project, take)]
    to_do = [take for take in ready if again or not is_heard(project, results, take)]
    if to_do:
        use_whisper()
        ear = _Ear(project, model)
        progress = Progress("listening", len(to_do))
        for number, take in enumerate(to_do, 1):
            results[take.name] = _listen_to(project, take, ear)
            write_file(project.listening_file, json.dumps(results, ensure_ascii=False, indent=1) + "\n")
            progress.update(number)
    places = sum(_show(take.scene, open_differences(results, take.scene)) for take in ready)
    if len(ready) < len(wanted):
        print(f"Not recorded yet: {', '.join(take.name for take in wanted if take not in ready)}")
    if places:
        print("\nListen to these places before changing anything: recognition is often wrong about names.\n"
              "To repair a sentence without recording its scene again, put \"x\" before the row and write\n"
              "it in other words as a short scene of its own, like \"== S04a\"; begin that scene with a\n"
              "neighbouring sentence, also muted, as a run-up. Then record and listen.\n"
              "What is right after all: listen ... --accept 12,30-31")
    return 0


def read_results(project: Project) -> dict:
    if not project.listening_file.is_file():
        return {}
    return json.loads(project.listening_file.read_text(encoding="utf-8"))


def is_heard(project: Project, results: dict, take: Take) -> bool:
    """Whether this very recording was listened to and has word times."""
    recording = load(project, take)
    return results.get(take.name, {}).get("recording") == take.key and bool(recording and recording["words"])


def open_differences(results: dict, scene: Scene) -> list[dict]:
    """What was heard differently in a scene, without sentences that are muted by now."""
    muted = {sentence.written for sentence in scene.sentences if sentence.muted}
    return [item for item in results.get(scene.name, {}).get("differences", []) if item["text"] not in muted]


class _Ear:
    """Whisper, asked for nothing but the words and their times."""

    def __init__(self, project: Project, model: str):
        model = model or largest_model()
        print(f"Listening with the model {model} (its first use downloads it)", flush=True)
        self.listener = Listener(model, beam=BEAM)
        self.language, self.prompt = project.language.code.split("-")[0], first_sentence(project.language)

    def hear(self, sound: np.ndarray) -> Heard:
        segments, _ = self.listener.listen(sound, self.language, self.prompt)
        return [(word.text, word.start, word.end) for segment in segments for word in segment.words]


def _listen_to(project: Project, take: Take, ear: _Ear) -> dict:
    recording, sentences = load(project, take), take.scene.sentences
    sound = audio(project.recordings / recording["sound"], rate=RATE)
    heard = ear.hear(sound)
    if not recording["words"]:
        _add_word_times(project, take, recording, heard)
    places, second_look, differences = _places(take, recording), {}, []
    for number, written, instead in compare(sentences, _text(heard)):
        if any(map(str.isdigit, instead)) and not any(map(str.isdigit, written)):
            verdict, alone = "number", ""                       # 30 instead of thirty: nothing to look at
        else:
            if number not in second_look:
                second_look[number] = _text(ear.hear(_alone(sound, *places[number]))) or "(nothing)"
            alone = second_look[number]
            verdict = "different" if compare([sentences[number]], alone) else "right alone"
        differences.append({"sentence": label(sentences[number]), "text": sentences[number].written,
                            "written": written, "heard": instead, "verdict": verdict, "alone": alone,
                            "sound": recording["sound"], "at": round(places[number][0], 2)})
    return {"recording": take.key, "heard": _text(heard), "differences": differences}


def _places(take: Take, recording: dict) -> list[tuple[float, float]]:
    """Beginning and end of every sentence in the recording [s]."""
    times = iter(recording["words"])
    own = [[next(times) for _ in tokens(sentence.text)] for sentence in take.scene.sentences]
    return [(said[0][1], said[-1][2]) for said in own]


def _alone(sound: np.ndarray, start: float, end: float) -> np.ndarray:
    """The sound of one sentence, with silence around it."""
    quiet = np.zeros(int(QUIET * RATE), np.float32)
    return np.concatenate([quiet, sound[int(max(0.0, start - AROUND) * RATE):int((end + AROUND) * RATE)], quiet])


def _add_word_times(project: Project, take: Take, recording: dict, heard: Heard) -> None:
    """A recording made elsewhere, without word times, gets them here."""
    sound = samples(project.recordings / recording["sound"])
    said = words_of_scene(sound, [tokens(sentence.text) for sentence in take.scene.sentences], heard)
    if said is None:
        fail(f"{take.name}: the recording does not contain the text of the scene, or a part of it is silent.\n"
             f"Listen to recordings/{recording['sound']}")
    recording |= {"times": "estimated", "words": said}
    save_description(project, take.key, recording)


def _show(scene: Scene, differences: list[dict]) -> int:
    """Print likely faults with all details, the others briefly. Returns the number of places to listen to."""
    faults = [item for item in differences if item["verdict"] == "different"]
    print(f"{scene.name}: " + (f"{counted(len(faults), 'place')} to listen to" if faults else "as written"))
    for item in faults:
        print(f"  {item['sentence']}\n"
              f"      written: {item['written'] or '(nothing)'} | heard: {item['heard'] or '(nothing)'}"
              f" | the sentence heard alone: {item['alone']}\n"
              f"      recordings/{item['sound']} at {clock(item['at'], 1)}")
    for verdict, about in (("number", "numbers"), ("right alone", "heard wrong only in the whole scene")):
        if others := [f"{item['written']} = {item['heard']}" for item in differences
                      if item["verdict"] == verdict]:
            print(f"  {about}: {'; '.join(others)}")
    return len(faults)
