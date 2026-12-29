"""fitting.py -- giving every sentence its place in the film.

  schedule    start, pauses and tempo of all clips
  report      how well the voice keeps step with the original
  fit         the step: writes plan.json (what the mix is made from) and words.json (time of every word)

A sentence starts a moment after the original speaker. If it is longer than its place, it runs into the
silence that follows. Only when that delays later sentences too much, the time is made up for, in this order:
start earlier, in the silence before; shorten the pauses inside sentences; speak a little faster. What still
does not fit has to be shortened in the script; the report says where.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict
from statistics import median

from common.languages import text_length
from common.media import clock, duration
from common.system import Progress, fail, write_file

from .cutting import Clip, cut_recording
from .elevenlabs import Take
from .project import Project, Timing, command, counted
from .recording import load, takes
from .script import LONG_AGO, Script, Sentence, label, spoken, tokens
from .sound import samples

WORTH_A_CUT = 0.005         # [s] smaller changes of a pause are not made
WORTH_KNOWING = 0.5         # [s] shorter silences inside a sentence do not go into the plan
MOST_SHOWN = 40             # late sentences in the report; the first repairs change the list anyway
ENOUGH_SPEECH = 10          # [s] of recordings that show the pace of the voice
TOO_LONG_SHOWN = 0.3        # [s] a voice may go on after the text on the picture has gone
FEW_SENTENCES = 3           # a scene of this size is usually a repair...
AROUND = 2                  # ...and is compared with so many sentences before and after it
STANDS_OUT = 2.5            # [dB] within one recording neighbours hardly ever differ so much


# ---------------------------------------------------------------- placing

def schedule(clips: list[Clip], timing: Timing) -> None:
    """Set start, pauses and tempo of all clips, which must be in the order of the film."""
    for clip in clips:
        clip.tempo, clip.early = 1.0, 0.0
        for pause in clip.pauses:
            pause.now = pause.length
    for last in range(len(clips)):
        _place(clips, last, last, timing)
        first = last - 1                    # beginning of the row of sentences that push one another
        while first > 0 and clips[first].pushed:
            first -= 1
        for remedy in (_start_earlier, _shorten_pauses, _speak_faster):
            if _too_late(clips[last], timing) > 0.01:
                remedy(clips, first, last, timing)
    _wait_for_speakers(clips, timing)
    for pause in (pause for clip in clips for pause in clip.pauses):
        if abs(pause.now - pause.length) < WORTH_A_CUT:
            pause.now = pause.length
    for before, clip in zip(clips, clips[1:]):
        clip.start = max(clip.start, before.end + timing.gap)


def _place(clips: list[Clip], first: int, last: int, timing: Timing) -> None:
    """Every sentence starts at its usual moment, or right after the one before it if that one still lasts."""
    for i in range(first, last + 1):
        clip = clips[i]
        usual = clip.sentence.cue + timing.lag
        possible = clips[i - 1].end + timing.gap if i else LONG_AGO
        clip.pushed = possible > usual
        clip.start = max(usual - clip.early, possible)


def _too_late(clip: Clip, timing: Timing) -> float:
    return clip.delay - timing.late


def _start_earlier(clips: list[Clip], first: int, last: int, timing: Timing) -> None:
    """The first sentence of the row moves into the silence before it, but some of it must stay audible."""
    head = clips[first]
    voice_before = clips[first - 1].end if first else LONG_AGO
    earliest = max(0.0, voice_before + timing.apart, head.sentence.quiet_since + timing.apart,
                   head.sentence.cue - timing.early)
    room = head.sentence.cue + timing.lag - earliest
    if room > 0.05:
        head.early = min(_too_late(clips[last], timing), room)
        _place(clips, first, last, timing)


def _shorten_pauses(clips: list[Clip], first: int, last: int, timing: Timing) -> None:
    """All pauses inside the sentences before the late one lose the same part of what they can lose."""
    pauses = [pause for clip in clips[first:last] for pause in clip.pauses]
    spare = sum(max(0.0, pause.now - timing.pause_min) for pause in pauses)
    if spare > 0.01:
        part = min(1.0, _too_late(clips[last], timing) / spare)
        for pause in pauses:
            pause.now -= part * max(0.0, pause.now - timing.pause_min)
        _place(clips, first, last, timing)


def _speak_faster(clips: list[Clip], first: int, last: int, timing: Timing) -> None:
    """One tempo for the whole row: a change from sentence to sentence would be heard."""
    row = clips[first:last]
    total = sum(clip.end - clip.start for clip in row)
    needed = total / max(0.1, total - _too_late(clips[last], timing))
    for clip in row:
        clip.tempo = min(timing.tempo, clip.tempo * needed)
    _place(clips, first, last, timing)


def _wait_for_speakers(clips: list[Clip], timing: Timing) -> None:
    """Where the person on screen stops in the middle of a sentence, the voice stops too, and both go on
    together, as long as this does not delay the next sentence."""
    for clip, following in zip(clips, [*clips[1:], None]):
        if clip.tempo > 1.001:
            continue
        free_until = following.sentence.cue + timing.lag - timing.gap if following else float("inf")
        for pause in clip.pauses:
            if pause.resumes is not None:
                wanted = pause.resumes + timing.lag - clip.in_film(pause.at + pause.length)
                pause.now += max(0.0, min(wanted, free_until - clip.end, pause.longest - pause.now))


# ---------------------------------------------------------------- report

def speaking_rate(project: Project, all_takes: list[Take]) -> tuple[float, bool]:
    """Characters per second, and whether this is the pace of the recordings or only an average."""
    characters = seconds = 0.0
    for take in all_takes:
        for sentence, start, end in spoken_times(project, take):
            characters += text_length(spoken(sentence.text))
            seconds += end - start
    return (characters / seconds, True) if seconds > ENOUGH_SPEECH else (project.language.speaking, False)


def spoken_times(project: Project, take: Take) -> list[tuple[Sentence, float, float]]:
    """(sentence, start, end) in a finished recording; an empty list when there is none yet."""
    recording = load(project, take)
    if not recording or not recording["words"]:
        return []
    times = iter(recording["words"])
    said = [[next(times) for _ in tokens(sentence.text)] for sentence in take.scene.sentences]
    return [(sentence, own[0][1], own[-1][2]) for sentence, own in zip(take.scene.sentences, said)]


def report(clips: list[Clip], timing: Timing, rate: float) -> None:
    """How well the voice keeps step with the original, and what has to be shortened. `rate` = characters per
    second, to say by how much."""
    delays = [clip.delay for clip in clips]
    print(f"  delay after the original speaker: median {median(delays):.2f} s, largest {max(delays):.2f} s")
    if faster := [clip for clip in clips if clip.tempo > 1.005]:
        most = 100 * (max(clip.tempo for clip in faster) - 1)
        print(f"  spoken faster: {len(faster)} of {counted(len(clips), 'sentence')}, by at most {most:.0f}% "
              f"({_some(clip.sentence.lines for clip in faster)})")
    if early := [clip.sentence.lines for clip in clips if clip.early > 0.02]:
        print(f"  started earlier, in the silence before: {len(early)} ({_some(early)})")
    changes = [(clip.sentence.lines, pause.now - pause.length) for clip in clips for pause in clip.pauses]
    if shorter := [change for _, change in changes if change < -0.02]:
        print(f"  pauses shortened: {len(shorter)}, together by {-sum(shorter):.1f} s")
    if longer := [f"{lines} by {change:.1f} s" for lines, change in changes if change > 0.02]:
        print(f"  pauses stretched to wait for the speaker: {len(longer)} ({_some(longer)})")
    if outlasting := [f"{clip.sentence.lines} by {clip.end - clip.sentence.vanishes:.1f} s" for clip in clips
                      if clip.sentence.vanishes and clip.end > clip.sentence.vanishes + TOO_LONG_SHOWN]:
        print(f"  still read when the text has left the picture: {len(outlasting)} ({_some(outlasting)})")
    if loud := [f"{clip.sentence.lines} {difference:+.1f} dB" for clip, difference in _standing_out(clips)]:
        print(f"  another loudness than the sentences around it, which belong to another recording: "
              f"{len(loud)} ({_some(loud)})")
    if late := [clip for clip in clips if clip.delay > timing.late + 0.25]:
        print(f"  TOO LATE: {counted(len(late), 'sentence')}. Shorten their text or the text before them:")
        for clip in late[:MOST_SHOWN]:
            too_much = (clip.delay - timing.late) * rate
            print(f"    {clip.delay:.1f} s after the speaker, about {too_much:.0f} characters too many: "
                  f"{label(clip.sentence)}")
        if len(late) > MOST_SHOWN:
            print(f"    and {len(late) - MOST_SHOWN} more")


def _standing_out(clips: list[Clip]) -> list[tuple[Clip, float]]:
    """Sentences of very short scenes that are louder or quieter than what is heard around them [dB]. Within
    one recording the voice keeps its level, but a repaired sentence is a new recording."""
    sizes = Counter(clip.scene for clip in clips)
    found = []
    for number, clip in enumerate(clips):
        near = [*clips[max(0, number - AROUND):number], *clips[number + 1:number + 1 + AROUND]]
        others = [other.loudness for other in near if other.scene != clip.scene and other.loudness is not None]
        if clip.loudness is not None and others and sizes[clip.scene] <= FEW_SENTENCES:
            difference = clip.loudness - median(others)
            if abs(difference) >= STANDS_OUT:
                found.append((clip, difference))
    return found


def _some(items: Iterable[str], most: int = 12) -> str:
    """The first few items of a list: "#1, #5 and 3 more"."""
    items = [f"#{item}" for item in items]
    return ", ".join(items[:most]) + (f" and {len(items) - most} more" if len(items) > most else "")


# ---------------------------------------------------------------- the step

def fit(project: Project, script: Script, incomplete: bool) -> int:
    """The step "fit"."""
    ready = _ready_recordings(project, script, incomplete)
    film_length = duration(project.need(project.video, "film"))
    clips, progress = [], Progress("cutting", len(ready))
    for number, (take, recording) in enumerate(ready, 1):
        sound = samples(project.recordings / recording["sound"])
        clips += cut_recording(take, recording, sound, script.subtitles, project.timing)
        progress.update(number)
    clips = sorted((clip for clip in clips if not clip.sentence.muted), key=lambda clip: clip.sentence.cue)
    schedule(clips, project.timing)
    _write_plan(project, script, clips, film_length)
    overlaps = sum(clip.end > following.start + 0.001 for clip, following in zip(clips, clips[1:]))
    print(f"{counted(len(clips), 'sentence')} from {counted(len(ready), 'recording')}, "
          f"{counted(overlaps, 'overlap')} -> plan.json, words.json")
    report(clips, project.timing, speaking_rate(project, [take for take, _ in ready])[0])
    if clips[-1].end > film_length:
        print(f"  THE FILM ENDS {clips[-1].end - film_length:.1f} s before the voice, which will be cut off: "
              f"shorten the last sentences")
    return 0


def _ready_recordings(project: Project, script: Script, incomplete: bool) -> list[tuple[Take, dict]]:
    """All recordings with their takes; stops with a list of reasons when something is missing."""
    ready, missing, without_times = [], [], []
    for take in takes(project, script):
        recording = load(project, take)
        if not recording:
            missing.append(take.name)
        elif not recording["words"]:
            without_times.append(take.name)
        else:
            ready.append((take, recording))
    problems = script.problems()
    if missing and not incomplete:
        problems.append(f"scenes without a recording: {', '.join(missing)} "
                        f"(record them, or try out the others with --incomplete)")
    if without_times:
        problems.append(f"recordings without word times, or with those of another text: "
                        f"{', '.join(without_times)} (the step \"listen\" finds the times)")
    if problems or not ready:
        fail("Cannot fit yet:\n  " + "\n  ".join(problems or ["there are no recordings"]))
    return ready


# ---------------------------------------------------------------- plan.json and words.json

def plan_state(project: Project, script: Script) -> str:
    """Changes whenever the plan would: with the text, the times, the recordings or the settings of timing."""
    parts = [asdict(project.timing)]
    for take in takes(project, script):
        recording = load(project, take)
        parts.append([take.key, recording["words"] if recording else None,
                      [[s.lines, s.cue, s.quiet_since, s.muted] for s in take.scene.sentences]])
    return hashlib.sha1(json.dumps(parts).encode()).hexdigest()[:12]


def current_plan(project: Project, script: Script) -> dict:
    """plan.json, if it still agrees with the script and the recordings."""
    if not project.plan_file.is_file():
        fail(f"There is no plan yet. Run: {command('fit', project.folder)}")
    plan = json.loads(project.plan_file.read_text(encoding="utf-8"))
    if plan["made_from"] != plan_state(project, script):
        fail(f"The script, the recordings or the settings changed after the last fit. "
             f"Run: {command('fit', project.folder)}")
    return plan


def _write_plan(project: Project, script: Script, clips: list[Clip], film_length: float) -> None:
    """Both files have one sentence per line, so they are easy to read and to compare."""
    plan, words = [], []
    for clip in clips:
        place = {"lines": clip.sentence.lines, "scene": clip.scene, "start": round(clip.start, 3),
                 "end": round(clip.end, 3), "duration": round(clip.end - clip.start, 3),
                 "tempo": round(clip.tempo, 4)}
        pauses = [[round(pause.middle, 5), round(pause.now - pause.length, 5)]
                  for pause in clip.pauses if pause.now != pause.length]
        silent = [[round(start, 3), round(end, 3)] for start, end in clip.silences(WORTH_KNOWING)]
        plan.append({**place, "delay": round(clip.delay, 3), "recording": clip.recording,
                     "cut": [round(moment, 5) for moment in clip.cut], "pauses": pauses, "silent": silent,
                     "text": clip.sentence.text})
        words.append({**place, "text": spoken(clip.sentence.text),
                      "words": [[word, round(clip.in_film(a), 3), round(clip.in_film(b), 3)]
                                for word, a, b in clip.words]})
    _write_sentences(project.plan_file, plan, version=1, made_from=plan_state(project, script),
                     film_length=round(film_length, 3))
    _write_sentences(project.words_file, words, version=1, language=project.language.code)


def _write_sentences(file, sentences: list[dict], **head) -> None:
    rows = ",\n".join("  " + json.dumps(sentence, ensure_ascii=False) for sentence in sentences)
    write_file(file, f"{json.dumps(head)[:-1]}, \"sentences\": [\n{rows}\n]}}\n")


def show_words(project: Project, start: float, end: float) -> int:
    """The step "words": what the voice says at a given moment."""
    if not project.words_file.is_file():
        fail(f"There are no word times yet. Run: {command('fit', project.folder)}")
    for row in json.loads(project.words_file.read_text(encoding="utf-8"))["sentences"]:
        if row["end"] >= start and row["start"] <= end:
            said = " ".join(f"{word}@{clock(a, 2)}" for word, a, _ in row["words"])
            print(f"{clock(row['start'], 2)}-{clock(row['end'], 2)}  {row['scene']} #{row['lines']}: {said}")
    return 0
