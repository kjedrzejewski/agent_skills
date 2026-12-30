"""overview.py -- the steps "check" (is the script ready to be recorded?) and "status" (what comes next?)."""
from __future__ import annotations

import json
import re

from common.languages import text_length
from common.media import clock

from . import numbering
from .cutting import Clip
from .elevenlabs import Take
from .fitting import plan_state, report, schedule, speaking_rate, spoken_times
from .listening import is_heard, open_differences, read_results
from .mixing import is_current
from .project import Project, command, counted
from .recording import SOUND_FILES, cost_text, load, missing_takes, takes, understands_tags
from .script import DEPENDABLE_TAGS, TAG, Script, Sentence, label, spoken

HARD_TO_SAY = re.compile(r"[\d%&€$£¥@+=/\\*<>^~|_]")     # read in another language, or left out
LONG_SCENE = 120                # [s] one bad word in a recording means recording all of it again
MARGIN = 0.12                   # [s] silence kept around a sentence
MOST_SHOWN = 40                 # missing recordings listed by name


# ---------------------------------------------------------------- the step "check"

def check(project: Project, script: Script) -> int:
    """The step "check": nothing is recorded. Returns 1 when lines are missing or used twice."""
    all_takes = takes(project, script)
    missing = missing_takes(project, all_takes)
    rate, is_real = speaking_rate(project, all_takes)
    for take in all_takes:
        print(_scene_row(take, script, take.key in {other.key for other in missing}))
    sentences = [sentence for sentence in script.sentences if not sentence.muted]
    print(f"{counted(len(script.scenes), 'scene')}, {counted(len(sentences), 'sentence')}; "
          f"{counted(len(script.unread), 'line')} not read\n"
          f"To record: {cost_text(project, all_takes, missing) if missing else 'nothing'}")

    recorded = {id(sentence): end - start for take in all_takes
                for sentence, start, end in spoken_times(project, take)}
    print(f"Expected, at {rate:.1f} characters per second "
          f"({'as in the recordings so far' if is_real else 'average of the language'})"
          + (f"; {counted(len(recorded), 'sentence')} as recorded" if recorded else "") + ":")
    clips = [Clip(sentence, recorded.get(id(sentence), _seconds(sentence, rate)) + MARGIN)
             for sentence in sorted(sentences, key=lambda sentence: sentence.cue)]
    schedule(clips, project.timing)
    report(clips, project.timing, rate)
    _show_advice(project, script, rate)
    problems = script.problems()
    for problem in problems:
        print(f"ERROR {problem}")
    if not problems and not project.numbered_file.is_file():
        numbering.remember(project)                         # a folder made before these numbers were watched
    return 1 if problems else 0


def _seconds(sentence: Sentence, rate: float) -> float:
    return text_length(spoken(sentence.text)) / rate


def _scene_row(take: Take, script: Script, is_missing: bool) -> str:
    scene = take.scene
    own = [sentence for sentence in scene.sentences if not sentence.muted] or scene.sentences
    end = script.subtitles[own[-1].last - 1].end
    return (f"  {scene.name:<6} {clock(own[0].cue):>8}-{clock(end):<8}"
            f"{counted(len(own), 'sentence'):>13} {len(take.text):>6} characters  "
            f"{'to record' if is_missing else 'recorded':<10} {scene.about}").rstrip()


def _show_advice(project: Project, script: Script, rate: float) -> None:
    """What is not an error, but usually sounds better when changed."""
    lengths = {scene.name: sum(_seconds(s, rate) for s in scene.sentences) for scene in script.scenes}
    if long := [f"{name} ({seconds:.0f} s)" for name, seconds in lengths.items() if seconds > LONG_SCENE]:
        print(f"Long scenes, better divided: {', '.join(long)}")
    tags = [tag[1:-1].strip() for sentence in script.sentences for tag in TAG.findall(sentence.text)]
    if tags and not understands_tags(project.settings.model):
        print(f"This model does not understand tone tags: {counted(len(tags), 'tag')} in brackets left out")
    else:
        if unusual := sorted(set(tags) - DEPENDABLE_TAGS):
            print(f"Unusual tone tags, better tried in one scene first: {', '.join(unusual)}")
        starts = {scene.name: scene.sentences[0] for scene in script.scenes}
        if risky := [name for name, first in starts.items() if TAG.match(first.text) and not first.muted]:
            print(f"Scenes that begin with a tone tag, so their first word may be misread; better give the "
                  f"first tag to the second sentence: {', '.join(risky)}")
    if hard := [s for s in script.sentences if HARD_TO_SAY.search(spoken(s.text))]:
        print("Digits or symbols, better written as they are said:")
        print("\n".join(f"  {label(sentence)}" for sentence in hard))


# ---------------------------------------------------------------- the step "status"

def status(project: Project, script: Script) -> int:
    """The step "status": every step with its state, and the command to run next."""
    states = {"check": _script_state(script), "record": _recording_state(project, script),
              "listen": _listening_state(project, script), "fit": _plan_state(project, script),
              "mix": _mix_state(project), "embed": _film_state(project)}
    for step, (done, about) in states.items():
        print(f"  {'✓' if done else '–'} {step:<7} {about}")
    to_do = [step for step, (done, _) in states.items() if not done]
    commands = [command(step, project.folder) + (" -o result.mkv" if step == "embed" else "") for step in to_do]
    if missing := missing_takes(project, takes(project, script)):
        print(f"Missing recordings. Made elsewhere, they go into recordings/ under these names, as "
              f"{', '.join(SOUND_FILES)}:")
        print("\n".join(f"  {take.key}  {take.name}" for take in missing[:MOST_SHOWN])
              + (f"\n  and {len(missing) - MOST_SHOWN} more" if len(missing) > MOST_SHOWN else ""))
    print(f"Next: {commands[0]}" if commands else "Everything is done.")
    if to_do[:2] == ["listen", "fit"] and all(_has_word_times(project, take) for take in takes(project, script)):
        print(f"or, without speech recognition: {commands[1]}")
    return 0


def _has_word_times(project: Project, take: Take) -> bool:
    recording = load(project, take)
    return bool(recording and recording["words"])


def _script_state(script: Script) -> tuple[bool, str]:
    problems = script.problems()
    return not problems, "; ".join(problems) or f"{counted(len(script.scenes), 'scene')}, all lines used"


def _recording_state(project: Project, script: Script) -> tuple[bool, str]:
    missing = [take.name for take in missing_takes(project, takes(project, script))]
    done = f"{len(script.scenes) - len(missing)} of {counted(len(script.scenes), 'scene')}"
    return not missing, done + (f", missing: {', '.join(missing)}" if missing else "")


def _listening_state(project: Project, script: Script) -> tuple[bool, str]:
    results, all_takes = read_results(project), takes(project, script)
    heard = [take for take in all_takes if is_heard(project, results, take)]
    different = sum(item["verdict"] == "different" for take in heard for item in open_differences(results, take.scene))
    about = f"{len(heard)} of {counted(len(all_takes), 'scene')}, {counted(different, 'place')} to listen to"
    return len(heard) == len(all_takes), about


def _plan_state(project: Project, script: Script) -> tuple[bool, str]:
    if not project.plan_file.is_file():
        return False, "not done"
    plan = json.loads(project.plan_file.read_text(encoding="utf-8"))
    if plan["made_from"] != plan_state(project, script):
        return False, "older than the script, the recordings or the settings"
    return True, f"{counted(len(plan['sentences']), 'sentence')} in place"


def _mix_state(project: Project) -> tuple[bool, str]:
    if not project.mix_file.is_file() or not project.plan_file.is_file():
        return False, "not done"
    current = is_current(project, json.loads(project.plan_file.read_text(encoding="utf-8")))
    return current, project.mix_file.name if current else "older than the plan or the settings"


def _film_state(project: Project) -> tuple[bool, str]:
    """The film written last, unless the mix has changed since."""
    if not project.levels_file.is_file():
        return False, "not done"
    levels = json.loads(project.levels_file.read_text(encoding="utf-8"))
    film = project.folder / levels.get("film", "")
    is_done = _mix_state(project)[0] and film.is_file()
    return is_done, film.name if is_done else "not done"
