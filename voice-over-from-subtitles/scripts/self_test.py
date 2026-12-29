#!/usr/bin/env python3
"""self_test.py -- makes a voice-over for a short generated clip: does everything work on this computer?

Usage:
  self_test.py                      about a minute; the files are deleted afterwards
  self_test.py --with-speech        also lets speech recognition check the recording; may download a model
  self_test.py --keep trial/        keep all files in this folder
  self_test.py --make-files . [--with-recordings]     only make the files that an example task in evals/ uses

Output: one line per step with its time; ✓ works, ✗ does not, – skipped because something is missing.
Exit code 0 = everything that could be tried works, 1 = something failed.

How it works: two people talk in English in a generated clip, and French subtitles are read over it. The
service that speaks is replaced by a stand-in on this computer (steps/stand_in.py), so nothing is sent
anywhere and nothing is paid.
"""
import argparse
import json
from pathlib import Path

from common.media import streams
from common.requirements import module_state
from common.sample import make_scene, voices
from common.subtitles import Subtitle, write_srt
from common.system import rerun_with, setup_console
from common.trial import Trial, expect

FRENCH = ["Bonsoir. C'est bien le phare ?", "Ça l'était, autrefois. Entrez, il pleut.",
          "Je cherche le capitaine Morris.", "Il est parti à neuf heures et demie.",
          "A-t-il laissé une lettre ?", "Pas de lettre. Seulement cette clé."]
LONGEST_DELAY = 1.6                     # [s]; the stand-in speaks more slowly than a real service
PROJECT = "scene.voice"


def make_files(folder: Path) -> None:
    """The clip without subtitles in the picture, and French subtitles for it."""
    scene = make_scene(folder, burn_in=False)
    write_srt(folder / "scene.fr.srt", [Subtitle(line["start"], line["end"], text)
                                        for line, text in zip(scene["lines"], FRENCH)])


def new_project(trial: Trial) -> None:
    trial.tool("voice_over.py", "new", PROJECT, "--subtitles", "scene.fr.srt", "--video", "scene.mp4",
               "--overwrite")


def run_steps(trial: Trial, with_speech: bool) -> None:
    from steps.stand_in import stand_in
    folder = trial.folder
    no_speech = (None if with_speech else "use --with-speech") or (
        None if voices("fr") else "no French voice in this system") or (
        None if module_state("whisper", "whisper") else "openai-whisper is missing")

    def draft() -> None:
        new_project(trial)
        trial.tool("voice_over.py", "check", PROJECT)

    def record() -> str:
        with stand_in("fr") as requests:
            trial.tool("voice_over.py", "record", PROJECT, allowed=(3,))
            expect(not requests, "something was recorded without consent to the cost")
            trial.tool("voice_over.py", "record", PROJECT, "--yes")
            first = len(requests)
            trial.tool("voice_over.py", "record", PROJECT, "--yes")
        expect(len(requests) == first, "the same scene was recorded twice")
        return f"{first} scene, only after consent, and only once"

    def fit() -> str:
        trial.tool("voice_over.py", "fit", PROJECT)
        plan = json.loads((folder / PROJECT / "plan.json").read_text(encoding="utf-8"))["sentences"]
        overlaps = sum(a["start"] + a["duration"] > b["start"] + 0.01 for a, b in zip(plan, plan[1:]))
        delay = max(sentence["delay"] for sentence in plan)
        expect(overlaps == 0, f"{overlaps} sentences overlap")
        expect(delay <= LONGEST_DELAY, f"a sentence is {delay:.1f} s late")
        return f"{len(plan)} sentences, latest {delay:.1f} s after the actor"

    def embed() -> str:
        trial.tool("voice_over.py", "embed", PROJECT, "-o", "result.mkv", "--overwrite")
        tracks = streams(folder / "result.mkv", "audio")
        expect(len(tracks) == 2, f"expected 2 sound tracks, found {len(tracks)}")
        expect(tracks[0]["disposition"]["default"] == 1, "the voice-over is not the default track")
        return "voice-over first and default, original second"

    trial.step("making the test clip", lambda: make_files(folder))
    trial.step("new voice-over, draft of the script", draft)
    trial.step("recording", record)
    trial.step("listening to the recording", lambda: trial.tool("voice_over.py", "listen", PROJECT) and None,
               missing=no_speech)
    trial.step("fitting to the original", fit)
    trial.step("mixing", lambda: trial.tool("voice_over.py", "mix", PROJECT) and None)
    trial.step("putting it into the film", embed)


def make_task_files(folder: Path, with_recordings: bool) -> None:
    """Files for an example task: clip and subtitles, and if wanted a voice-over that is recorded already."""
    trial = Trial("Files for the task", str(folder))
    make_files(folder)
    if with_recordings:
        from steps.stand_in import stand_in
        new_project(trial)
        with stand_in("fr"):
            trial.tool("voice_over.py", "record", PROJECT, "--yes")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--with-speech", action="store_true", help="also try speech recognition")
    parser.add_argument("--keep", metavar="FOLDER", help="keep all files in this folder")
    parser.add_argument("--make-files", metavar="FOLDER", help="only make files for the tasks in evals/")
    parser.add_argument("--with-recordings", action="store_true", help="with --make-files: add scene.voice/")
    options = parser.parse_args()
    rerun_with("PIL", how_to_install="Install it with: python3 -m pip install numpy pillow")
    if options.make_files:
        make_task_files(Path(options.make_files), options.with_recordings)
        return 0
    trial = Trial("From subtitles to a film with a voice", options.keep)
    run_steps(trial, options.with_speech)
    return trial.finish()


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
