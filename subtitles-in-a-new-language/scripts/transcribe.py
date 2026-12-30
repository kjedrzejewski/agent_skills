#!/usr/bin/env python3
"""transcribe.py -- speech to text: what is said in a film or a recording, with exact times.

Usage:
  transcribe.py movie.mkv --lang ja                      -> movie.asr.srt and movie.asr.json
  transcribe.py movie.mkv --lang de --track 0:a:1 --start 10:00 --end 20:00 -o scene.asr.srt
  transcribe.py lecture.mp3 --lang auto --model turbo    find out the language, use a faster model
  transcribe.py movie.mkv --lang es --prompt "Lucía, Martín, Farmacia Salgado"
  transcribe.py movie.mkv --lang fr --words              also the time of every word (in the JSON file)

Output:
  movie.asr.srt    one sentence or phrase per subtitle
  movie.asr.json   "segments": start, end, text, confidence (0-1), "suspicious": why this was probably never
                   said, and with --words "words": [[word, start, end], ...]
  Where there is only music or silence, speech recognition invents text. Suspicious segments stay in the
  JSON file, are left out of the SRT and are listed at the end; --keep-suspicious puts them into the SRT.

How it works:
  The sound is cut into chunks of about 5 minutes, always in a quiet moment, so that no word is cut. Every
  finished chunk is saved at once (movie.asr.work/); after an interruption the same command goes on with the
  first missing chunk. Whisper listens to each chunk, and then again, in shorter pieces, to those places where
  there is sound but no believable text: music often makes it miss a whole half-minute with speech in it.
  The prompt helps with the spelling of names, but only in the first half-minute of what is heard. So the
  places where something sounds almost like one of its names, or where Chinese came out in the wrong script,
  are heard once more, in short pieces; the new text is used if it says the same otherwise.
  Starts and ends are moved to where the voice rises and falls. openai-whisper does the listening and
  downloads its model at first use (large-v3: 3 GB).
"""
from __future__ import annotations

import argparse
import json
import shutil
import signal
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from common.languages import find_language, language, wrap
from common.media import audio, clock, parse_time, probe
from common.sounds import sounds_of
from common.speech import (DEFAULT_MODEL, MODELS, RATE, Listener, Segment, explained, first_sentence,
                           use_whisper)
from common.subtitles import Subtitle, write_srt
from common.system import SYSTEM, Progress, fail, memory_gb, rerun_with, setup_console, write_file

rerun_with("numpy", how_to_install="python3 -m pip install numpy")          # another Python may have it

import numpy as np                                                          # noqa: E402
from speech.doubts import SILENCE, find_doubts                              # noqa: E402
from speech.sentences import tidy                                           # noqa: E402
from speech.sound import STEP, cut_when_quiet, sound_level                  # noqa: E402
from speech.spelling import misspelled, names_in, says_the_same             # noqa: E402

EMPTY = 3.0             # seconds without believable text that are worth a second listening
PIECE, REACH = 12, 4    # length of the pieces for it: 12 ± 4 s, short enough to separate speech from music
MARGIN = 0.3            # seconds of silence left around them, so that no first consonant is lost
SHORTEST = 0.5          # seconds; in less than that no name can be heard better
SAMPLES = 5             # places where the language is examined with --lang auto


@dataclass
class Recording:
    """The sound to transcribe. Times inside it count from its first sample, which is `start` in the file."""
    samples: np.ndarray
    level: np.ndarray       # loudness, one value every STEP seconds
    loud: float             # level of its loud parts
    start: float

    @property
    def seconds(self) -> float:
        return len(self.samples) / RATE

    def part(self, start: float, end: float) -> "Recording":
        samples = self.samples[int(start * RATE):int(end * RATE)]
        level = self.level[int(start / STEP):int(end / STEP)]
        return Recording(samples, level, self.loud, self.start + start)


# ---------------------------------------------------------------- listening

def empty_places(segments: list[Segment], sound: Recording) -> list[tuple[float, float]]:
    """Stretches with sound but without believable text, with a small margin."""
    believable = [time for s in segments if not s.suspicious for time in (s.start, s.end)]
    borders = [0.0, *believable, sound.seconds]
    places = []
    for start, end in zip(borders[::2], borders[1::2]):
        level = sound.level[int(start / STEP):int(end / STEP)]
        audible = np.flatnonzero(level > sound.loud - SILENCE) * STEP
        if end - start >= EMPTY and len(audible) * STEP >= EMPTY / 2:
            places.append((start + max(0, audible[0] - MARGIN), min(end, start + audible[-1] + MARGIN)))
    return places


def shifted(segments: list[Segment], seconds: float) -> list[Segment]:
    """The same segments on a time line that began `seconds` earlier."""
    for segment in segments:
        segment.start, segment.end = segment.start + seconds, segment.end + seconds
        for word in segment.words:
            word.start, word.end = word.start + seconds, word.end + seconds
    return segments


def spelled_better(listener: Listener, sound: Recording, segments: list[Segment], lang: str,
                   prompt: str, names: list[str]) -> list[Segment]:
    """The same segments, but places with a doubtful spelling are heard again with the prompt right before
    them. Only an answer that says the same otherwise is taken."""
    table = find_language(lang)
    sounds = sounds_of(table)
    for group in misspelled([s for s in segments if not s.suspicious], names, table, sounds):
        first, last = group[0].start, group[-1].end
        if last - first < SHORTEST:
            continue
        before = max((s.end for s in segments if s.start < first), default=0.0)     # a margin without the
        after = min((s.start for s in segments if s.end > last), default=sound.seconds)     # words next to it
        start = min(first, max(before, first - MARGIN))
        piece = sound.part(start, max(last, min(after, last + MARGIN)))
        found, _ = listener.listen(piece.samples, lang.split("-")[0], prompt, False)
        find_doubts(found, piece.level, piece.loud)
        found = shifted(found, start)
        if found and not any(s.suspicious for s in found) and says_the_same(group, found, sounds):
            old = {id(s) for s in group}
            segments = [*(s for s in segments if id(s) not in old), *found]
    return sorted(segments, key=lambda s: s.start)


def hear(listener: Listener, sound: Recording, lang: str, prompt: str, report) -> list[Segment]:
    """Everything said in one chunk: a first listening, a second one where the first found nothing, and one
    for doubtful spellings.

    The second one must differ to be of use: other borders and no prompt, because a prompt can make Whisper
    miss speech. Only the first sentence stays, which decides on the script; where nothing is heard with it,
    it is left out too. `report` is called with the part of the work that is done, 0…1."""
    code, table = lang.split("-")[0], find_language(lang)
    beginning = first_sentence(table) if table else ""
    full_prompt = f"{beginning} {prompt}".strip()
    segments, _ = listener.listen(sound.samples, code, full_prompt, True,
                                  lambda seconds: report(0.6 * seconds / sound.seconds))
    find_doubts(segments, sound.level, sound.loud)
    pieces = []
    for start, end in empty_places(segments, sound):
        borders = cut_when_quiet(sound.level, start, end, PIECE, REACH)
        pieces += zip(borders, borders[1:])
    for number, (start, end) in enumerate(pieces, 1):
        piece = sound.part(start, end)
        for hint in dict.fromkeys((beginning, "")):
            found, _ = listener.listen(piece.samples, code, hint, False)
            find_doubts(found, piece.level, piece.loud)
            found = [s for s in found if not s.suspicious]
            if found:
                break
        segments += shifted(found, start)
        report(0.6 + 0.2 * number / len(pieces))
    if full_prompt:
        segments = spelled_better(listener, sound, segments, lang, full_prompt, names_in(prompt))
    segments.sort(key=lambda s: s.start)
    find_doubts(segments, sound.level, sound.loud)          # loops may show only with all pieces together
    believable = tidy([s for s in segments if not s.suspicious], sound.level, table)
    return sorted([*believable, *(s for s in segments if s.suspicious)], key=lambda s: s.start)


def recognise_language(listener: Listener, sound: Recording) -> str:
    """The language of most of the text in several samples: a single one could hit music or a quotation."""
    votes: Counter[str] = Counter()
    for i in range(SAMPLES if sound.seconds > 60 else 1):
        middle = (i + 0.5) / SAMPLES * sound.seconds if sound.seconds > 60 else 15
        sample = sound.part(max(0, middle - 15), min(sound.seconds, middle + 15))
        segments, found = listener.listen(sample.samples, patient=False)
        find_doubts(segments, sample.level, sample.loud)
        votes[found] += 1 + sum(len(s.text) for s in segments if not s.suspicious)
    ranking = votes.most_common()
    print(f"Language: {ranking[0][0]} (characters heard: {', '.join(f'{name} {n}' for name, n in ranking)})")
    return ranking[0][0]


# ---------------------------------------------------------------- saved chunks

def hold(folder: Path) -> object:
    """Keep other runs of the same command away until this one ends; the system frees the lock by itself."""
    file = open(folder / "lock", "w")
    try:
        if SYSTEM == "Windows":
            import msvcrt
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        fail(f"Another run is already working on this ({folder}).")
    except OSError:
        pass                                                # some network drives know no locks
    return file


def to_json(segment: Segment, with_words: bool) -> dict:
    """A segment as it is saved; "suspicious" only where there is a reason."""
    data = {"start": round(segment.start, 3), "end": round(segment.end, 3), "text": segment.text,
            "confidence": round(segment.confidence, 2)}
    if segment.suspicious:
        data["suspicious"] = segment.suspicious
    if with_words:
        data["words"] = [[w.text.strip(), round(w.start, 3), round(w.end, 3)] for w in segment.words]
    return data


def json_lines(head: dict, segments: list[dict]) -> str:
    """JSON with one segment per line, easy to read and to compare."""
    rows = ",\n".join("  " + json.dumps(segment, ensure_ascii=False) for segment in segments)
    return json.dumps(head, ensure_ascii=False)[:-1] + ', "segments": [\n' + rows + "\n]}\n"


def transcribe(listener: Listener, sound: Recording, job: dict, work: Path) -> tuple[str, list[dict]]:
    """(language, segments). Finished chunks come from the work folder, missing ones are heard and saved."""
    lang = job["language"]
    if lang == "auto":
        note = work / "language.txt"
        if not note.exists():
            write_file(note, recognise_language(listener, sound))
        lang = note.read_text(encoding="utf-8")
    borders = cut_when_quiet(sound.level, 0, sound.seconds, job["chunk"], max(5, job["chunk"] / 10))
    progress, result = Progress("listening", sound.seconds), []
    for number, (start, end) in enumerate(zip(borders, borders[1:]), 1):
        file = work / f"chunk_{number:04d}.json"
        if not file.exists():
            segments = hear(listener, sound.part(start, end), lang, job["prompt"],
                            lambda done: progress.update(start + done * (end - start)))
            segments = [to_json(s, job["words"]) for s in shifted(segments, sound.start + start)]
            write_file(file, json_lines({"chunk": number, "start": start, "end": end}, segments))
        else:
            progress.update(end)
        result += json.loads(file.read_text(encoding="utf-8"))["segments"]
    return lang, result


# ---------------------------------------------------------------- results

def write_subtitles(path: Path, lang: str, segments: list[dict], keep_suspicious: bool) -> None:
    """The SRT, and a list of what was left out of it."""
    kept = [s for s in segments if keep_suspicious or "suspicious" not in s]
    table = find_language(lang)
    texts = [wrap(s["text"], table) if table else s["text"] for s in kept]
    write_srt(path, [Subtitle(s["start"], s["end"], text) for s, text in zip(kept, texts)])
    print(f"{path}: {len(kept)} subtitles")
    doubtful = [s for s in segments if "suspicious" in s]
    if doubtful:
        where = "marked in the JSON file" if keep_suspicious else "left out, only in the JSON file"
        print(f"Suspicious: {len(doubtful)} ({where})")
        for s in doubtful[:30]:
            print(f"  {clock(s['start'], 1):>9}  {s['suspicious']}: {s['text'][:70]}")
        if len(doubtful) > 30:
            print(f"  … and {len(doubtful) - 30} more")


def warn_about_memory(model: str) -> None:
    """A model that does not fit makes the whole computer crawl, so it is better to know before."""
    need = dict(MODELS).get(model, 0)
    _, free = memory_gb()
    if need > free:
        print(f"Note: the model {model} can take up to {need} GB of memory and {free:.0f} GB are free. "
              f"If the computer slows down, stop with Ctrl-C and use --model turbo, medium or small.")


def parse_options() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", help="film or sound recording")
    ap.add_argument("--lang", required=True, help="spoken language (ja, de, …) or auto")
    ap.add_argument("-o", "--output", help="the SRT file; default: <file>.asr.srt next to the film")
    ap.add_argument("--track", default="0:a:0", help="sound track: 0:a:0 = the first (default)")
    ap.add_argument("--start", type=parse_time, default=0.0, help="transcribe only from this time on")
    ap.add_argument("--end", type=parse_time, help="… and up to this time")
    ap.add_argument("--prompt", default="", help="names and terms the way they are written")
    ap.add_argument("--words", action="store_true", help="save the time of every word in the JSON file")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="large-v3 (default, best), turbo, medium, small…")
    ap.add_argument("--device", choices=["auto", "cuda", "mps", "cpu"], default="auto")
    ap.add_argument("--beam", type=int, default=0, help="answers compared at each step; more is slower "
                                                        "(default 5, on Apple graphics 2)")
    ap.add_argument("--chunk", type=float, default=300, help="seconds between saved results (default 300)")
    ap.add_argument("--keep-suspicious", action="store_true", help="put suspicious segments into the SRT")
    ap.add_argument("--overwrite", action="store_true", help="replace existing results")
    options = ap.parse_args()
    if options.chunk < 30:
        ap.error("--chunk must be at least 30 seconds, the length Whisper hears at once")
    if options.end is not None and options.end <= options.start:
        ap.error("--end must be later than --start")
    if options.output and Path(options.output).suffix.lower() != ".srt":
        ap.error("the name after -o must end with .srt; the JSON file gets the same name")
    return options


def job_of(options: argparse.Namespace) -> dict:
    """Everything the result depends on. The same job gives the same text, so its parts can be used again."""
    source = Path(options.file)
    lang = options.lang if options.lang == "auto" else language(options.lang).code
    return {"file": source.name, "bytes": source.stat().st_size, "track": options.track,
            "start": options.start, "end": options.end, "language": lang,
            "model": options.model, "beam": options.beam, "prompt": options.prompt, "chunk": options.chunk,
            "words": options.words}


def differences(job: dict, earlier: Path) -> str:
    """Which settings of an earlier run were different, e.g. "model turbo, chunk 60.0"; "" = none."""
    old = json.loads(earlier.read_text(encoding="utf-8")).get("job", {})
    return ", ".join(f"{name} {old.get(name)}" for name, value in job.items() if old.get(name) != value)


def check_earlier_results(job: dict, files: list[Path], srt: Path, overwrite: bool) -> None:
    """Results and chunks of other settings must not be mixed with this run or replaced without asking."""
    for file in files:
        if file.exists() and differences(job, file) and not overwrite:
            fail(f"{file} comes from other settings: {differences(job, file)}.\n"
                 f"Use the same ones to go on, another name with -o, or --overwrite to start anew.")
    if srt.exists() and not overwrite:
        fail(f"{srt} exists already; choose another name with -o or add --overwrite")


def read_sound(options: argparse.Namespace) -> Recording:
    samples = audio(options.file, options.track, options.start, options.end, rate=RATE)
    if len(samples) < RATE / 2:
        fail("There is no sound between these times.")
    level = sound_level(samples)
    return Recording(samples, level, float(np.percentile(level, 95)), options.start)


def main() -> int:
    options = parse_options()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))     # stopping this process stops its helpers too
    source = Path(options.file)
    if not any(stream["codec_type"] == "audio" for stream in probe(source)["streams"]):
        fail(f"No sound in the file: {source}")
    srt = Path(options.output) if options.output else source.with_name(f"{source.stem}.asr.srt")
    transcript, work = srt.with_suffix(".json"), srt.with_suffix(".work")
    settings = work / "settings.json"
    use_whisper()                                               # may continue in another Python from here on
    job = job_of(options)

    if transcript.exists() and not differences(job, transcript):    # done before; the SRT may be wanted anew
        if srt.exists() and not options.overwrite:
            print(f"{srt} is ready, made with the same settings (--overwrite writes it anew)")
        else:
            saved = json.loads(transcript.read_text(encoding="utf-8"))
            write_subtitles(srt, saved["language"], saved["segments"], options.keep_suspicious)
        return 0
    check_earlier_results(job, [transcript, settings], srt, options.overwrite)
    sound = read_sound(options)
    work.mkdir(parents=True, exist_ok=True)
    lock = hold(work)
    if settings.exists() and differences(job, settings):
        for file in (*work.glob("chunk_*.json"), work / "language.txt"):
            file.unlink(missing_ok=True)
    write_file(settings, json.dumps({"job": job}, ensure_ascii=False, indent=1))
    warn_about_memory(options.model)
    listener = Listener(options.model, options.device, options.beam)
    print(f"{source.name}: {clock(sound.seconds)} of sound, {options.model} on {listener.device}")
    try:
        lang, segments = transcribe(listener, sound, job, work)
    except KeyboardInterrupt:
        fail(f"\nStopped. Finished chunks are in {work}; the same command goes on from there.", 130)
    except RuntimeError as problem:
        fail(f"openai-whisper stopped: {explained(problem)}")
    head = {"version": 1, "video": source.name, "language": lang, "job": job}
    write_file(transcript, json_lines(head, segments))
    write_subtitles(srt, lang, segments, options.keep_suspicious)
    lock.close()
    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    setup_console()
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
