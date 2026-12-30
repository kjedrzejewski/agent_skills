#!/usr/bin/env python3
"""voice_over.py -- a voice-over for a film, made from its subtitles: one voice over the quieter original.

Usage:
  voice_over.py new movie.voice --subtitles movie.de.srt --video movie.mkv    settings, draft of the script
  voice_over.py check movie.voice                     is every line used, what fits, what will it cost
  voice_over.py compare movie.voice                   original, subtitles and voice side by side: the same sense?
  voice_over.py correct movie.voice script.fixes.txt  put the corrections of the checker into the script
  voice_over.py record movie.voice --only S01 --yes   make recordings (--yes: the user agrees to the cost)
  voice_over.py listen movie.voice                    compare the recordings with the script
  voice_over.py fit movie.voice                       cut into sentences, place them in the film
  voice_over.py mix movie.voice --duck -14            put the voice over the quieter original
  voice_over.py embed movie.voice -o movie.voice-over.mkv --subtitles "movie.de.signs.ass; default" movie.de.srt
  voice_over.py words movie.voice --start 1:20 --end 1:30    what the voice says at a given moment
  voice_over.py renumber movie.voice                  after lines were added to the subtitles or taken out
  voice_over.py status movie.voice                    what is done and what comes next
Recordings can also be made elsewhere: `status` shows the names of the sound files that are missing.

Output: everything stays in the folder (movie.voice).
  voice_over.json  settings, explained in the file itself   script.txt   what the voice says, to be edited
  script.srt       the subtitles its numbers belong to
  comparison.md    original, subtitles and voice side by side
  recordings/      sound and times of the words             plan.json    place of every sentence
  words.json       time of every word in the film           voice.flac   the voice alone
  mix.m4a          the voice over the original              mix.json     levels that were used

How it works: a whole scene is one recording, so the voice flows through a conversation instead of starting
every line anew. The recording is cut only between sentences, and each sentence goes back to its place in the
film, a moment after the original speaker. A sentence that is too long uses the silence around it, then
shorter pauses, then a slightly faster tempo; what still does not fit is reported and has to be shortened in
the script. A recording is named after its text, voice and settings, so nothing is recorded or paid for twice.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from common.media import parse_time
from common.results import end_like_ctrl_c
from common.system import fail, rerun_with, setup_console


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True, metavar="STEP",
                                  title="steps (each has its own --help)")

    def step(name: str, about: str) -> argparse.ArgumentParser:
        found = steps.add_parser(name, help=about, description=about)
        found.add_argument("folder", type=Path, metavar="FOLDER", help="the voice-over folder: movie.voice")
        return found

    new = step("new", "start a folder with settings and the draft of the script")
    new.add_argument("--subtitles", type=Path, required=True, help="subtitles in the language of the voice")
    new.add_argument("--video", type=Path, help="the film; can be left out until the step fit")
    new.add_argument("--track", default="", help="original soundtrack, e.g. 0:a:1 (default: the first one)")
    new.add_argument("--cues", type=Path, help="cues.json with speakers, tone and songs")
    new.add_argument("--lang", default="", help="language of the voice (default: from the file name)")
    new.add_argument("--voice", default="", help="identifier of an ElevenLabs voice (default: Bill)")
    new.add_argument("--model", default="", help="speech model of ElevenLabs (default: eleven_v4)")
    new.add_argument("--earlier", nargs="+", action="extend", default=[], metavar="FOLDER",
                     help="voice-overs of other films, e.g. \"episodes/*/voice\": a scene that comes back, such "
                     "as an advertisement, is taken from there with its recording")
    new.add_argument("--overwrite", action="store_true", help="replace settings and script; recordings stay")

    step("check", "check the script: lines, expected delays, characters and cost; records nothing")

    compare = step("compare", "original, subtitles and voice side by side: does the voice still say the same?")
    compare.add_argument("--cues", type=Path, help="cues.json with the original text and the speakers; remembered")

    correct = step("correct", "put corrected sentences from a table into the script")
    correct.add_argument("fixes", type=Path, metavar="script.fixes.txt", help="rows \"12-13 | text || reason\"")

    record = step("record", "make the recordings that are missing")
    record.add_argument("--only", default="", metavar="S04,S07", help="only these scenes")
    record.add_argument("--yes", action="store_true", help="the user agrees to the cost")

    listen = step("listen", "compare the recordings with the script by speech recognition")
    listen.add_argument("--only", default="", metavar="S04,S07", help="only these scenes")
    listen.add_argument("--model", default="", help="Whisper model (default: the largest that memory allows)")
    listen.add_argument("--again", action="store_true", help="also scenes that were listened to before")
    listen.add_argument("--accept", default="", metavar="12,30-31", help="these sentences are right although "
                        "something else was heard")

    fit = step("fit", "cut the recordings into sentences and place them in the film")
    fit.add_argument("--incomplete", action="store_true", help="leave out scenes that are not recorded yet")

    mix = step("mix", "put the voice over the quieter original")
    mix.add_argument("-o", "--output", type=Path, help="a copy for other programs: .m4a, .flac, .wav")
    mix.add_argument("--duck", type=float, help="level of the original under the voice, in dB; remembered")
    mix.add_argument("--level", type=float, help="loudness of the voice against the original, in LU; "
                     "remembered")
    mix.add_argument("--overwrite", action="store_true", help="replace the file given with -o")

    embed = step("embed", "the film with the voice-over as its first audio track")
    embed.add_argument("-o", "--output", type=Path, required=True, help="the new film, .mkv or .mp4")
    embed.add_argument("--subtitles", nargs="+", action="extend", default=[], metavar="FILE",
                       help="subtitles to add: a file, or \"file=…; lang=de; title=…; default\"; one marked "
                       "\"default\" is shown when the film starts")
    embed.add_argument("--no-subtitles", action="store_true", help="leave out the subtitles the film has")
    embed.add_argument("--font", type=Path, action="append", default=[], metavar="FILE",
                       help="attach a font for styled subtitles (MKV only)")
    embed.add_argument("--title", help="title of the film")
    embed.add_argument("--voice-title", metavar="TEXT", help="name of the voice-over track in the player")
    embed.add_argument("--describe", action="append", default=[], metavar="TRACK",
                       help="another language or title for a track the film has: \"0:a:0; lang=ja; title=…\"")
    embed.add_argument("--overwrite", action="store_true", help="replace an existing result")

    words = step("words", "what the voice says at a given moment")
    words.add_argument("--start", type=parse_time, default=0.0, help="83.5 or 1:23.5")
    words.add_argument("--end", type=parse_time, default=float("inf"))

    renumber = step("renumber", "after lines were added to the subtitles or taken out: new numbers for the script")
    renumber.add_argument("--before", type=Path, metavar="FILE", help="the subtitles that the script was written "
                          "for (default: script.srt in the folder)")

    step("status", "what is done and what comes next")
    return parser.parse_args()


def main() -> int:
    options = arguments()
    rerun_with("numpy", how_to_install="Install it: python3 -m pip install numpy")
    from steps import comparing, embedding, fitting, listening, mixing, numbering, overview, recording, starting
    from steps.project import open_project
    from steps.script import read_script

    if options.step == "new":
        return starting.new(options)
    project = open_project(options.folder)
    if options.step == "words":
        return fitting.show_words(project, options.start, options.end)
    if options.step == "renumber":
        return numbering.renumber(project, options.before)
    numbering.check(project)
    script = read_script(project)
    if options.step in ("check", "record", "status"):
        recording.borrow(project, script)
    if options.step == "check":
        return overview.check(project, script)
    if options.step == "status":
        return overview.status(project, script)
    if options.step == "compare":
        return comparing.compare(project, script, options.cues)
    if options.step == "correct":
        return comparing.correct(project, script, options.fixes)
    if options.step == "record":
        return recording.record(project, script, options.only, options.yes)
    if options.step == "listen" and options.accept:
        return listening.accept(project, script, options.accept)
    if options.step == "listen":
        return listening.listen(project, script, options.only, options.model, options.again)
    if options.step == "fit":
        return fitting.fit(project, script, options.incomplete)

    plan = fitting.current_plan(project, script)
    if options.step == "embed":
        return embedding.embed(project, plan, options)
    mixing.remember_levels(project, options.duck, options.level)
    return mixing.mix(project, plan, options.output, options.overwrite)


if __name__ == "__main__":
    setup_console()
    end_like_ctrl_c()
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        fail("\nInterrupted. The same command goes on where it stopped.")
