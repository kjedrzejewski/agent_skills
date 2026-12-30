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
from dataclasses import replace
from pathlib import Path

from common.media import streams
from common.requirements import module_state
from common.sample import make_scene, voices
from common.subtitles import Subtitle, read_subtitles, write_srt
from common.system import rerun_with, setup_console
from common.trial import Trial, expect

FRENCH = ["Bonsoir. C'est bien le phare ?", "Ça l'était, autrefois. Entrez, il pleut.",
          "Je cherche le capitaine Morris.", "Il est parti à neuf heures et demie.",
          "A-t-il laissé une lettre ?", "Pas de lettre. Seulement cette clé."]
LONGEST_DELAY = 1.6                     # [s]; the stand-in speaks more slowly than a real service
PROJECT = "scene.voice"
REPAIRED = """\
== S01
1 | [calm] Bonsoir. C'est bien le phare ? Je le cherche depuis ce matin, et maintenant il fait presque nuit.
x 2 | Ça l'était, autrefois.
3-6 | Je cherche le capitaine Morris.
== S01a the second line again
x 1 | [calm] Bonsoir.
2 | Entrez, il pleut.
"""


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

    def repair() -> str:
        """A title read for too long, a scene that begins with a tag, a muted sentence and its repair."""
        lines = read_subtitles(folder / "scene.fr.srt")
        cues = [{"n": s.number, "start": s.start, "end": s.end, "text": s.text,
                 "kind": "title" if s.number == 1 else "dialogue"} for s in lines]
        (folder / "cues.json").write_text(json.dumps({"cues": cues}), encoding="utf-8")
        trial.tool("voice_over.py", "new", "repair.voice", "--subtitles", "scene.fr.srt", "--video", "scene.mp4",
                   "--cues", "cues.json", "--overwrite")
        (folder / "repair.voice/script.txt").write_text(REPAIRED, encoding="utf-8")
        output = trial.tool("voice_over.py", "check", "repair.voice")
        expect("text has left the picture: 1 (#1 " in output, "a title that is read for too long was not named")
        expect("second sentence: S01\n" in output + "\n", "the wrong scenes are said to begin with a tone tag")
        heard = {name: {"differences": [{"sentence": "#2 at 0:04.0", "text": text, "written": "a", "heard": "b",
                                         "verdict": "different"}]}
                 for name, text in (("S01", "Ça l'était, autrefois."), ("S01a", "Entrez, il pleut."))}
        listened = folder / "repair.voice/listening.json"
        listened.write_text(json.dumps(heard), encoding="utf-8")
        trial.tool("voice_over.py", "listen", "repair.voice", "--accept", "2")
        verdicts = [scene["differences"][0]["verdict"] for scene in json.loads(listened.read_text("utf-8")).values()]
        expect(verdicts == ["different", "accepted"], "the muted sentence was accepted together with its repair")
        return "too long titles, risky beginnings, muted sentences"

    def come_back() -> str:
        """The scene returns in another film: nobody writes it again, and nobody pays for it again."""
        moved = [replace(line, start=line.start + 40, end=line.end + 40)
                 for line in read_subtitles(folder / "scene.fr.srt")]
        write_srt(folder / "later.fr.srt", [Subtitle(1.0, 3.0, "Une autre histoire commence."), *moved])
        trial.tool("voice_over.py", "new", "other/later.voice", "--subtitles", "later.fr.srt",
                   "--earlier", "*.voice", "--overwrite")
        script = (folder / "other/later.voice/script.txt").read_text(encoding="utf-8")
        expect(f"the same as S01 in {folder.name}/{PROJECT}" in script and "\n2 | " in script,
               f"the earlier scene was not taken over: {script[-600:]}")
        with stand_in("fr") as requests:
            trial.tool("voice_over.py", "record", "other/later.voice", "--yes")
        expect(len(requests) == 1 and "autre histoire" in requests[0], f"recorded: {requests}")
        return "written and recorded only once"

    def renumber() -> str:
        """A line is added to the subtitles after the script was written."""
        lines = read_subtitles(folder / "scene.fr.srt")
        write_srt(folder / "added.fr.srt", lines)
        trial.tool("voice_over.py", "new", "added.voice", "--subtitles", "added.fr.srt", "--overwrite")
        (folder / "added.voice/script.txt").write_text(REPAIRED, encoding="utf-8")
        write_srt(folder / "added.fr.srt", [Subtitle(0.0, 0.4, "D'après un roman"), *lines])
        refusal = trial.tool("voice_over.py", "check", "added.voice", allowed=(1,))
        expect("renumber added.voice" in refusal, "old numbers were used with new subtitles")
        output = trial.tool("voice_over.py", "renumber", "added.voice")
        script = (folder / "added.voice/script.txt").read_text(encoding="utf-8")
        expect("x 3 | Ça" in script and "4-7 | Je" in script and "1 | D'après un roman" in output,
               f"wrong numbers: {script}")
        expect("ERROR" not in trial.tool("voice_over.py", "check", "added.voice", allowed=(1,)).replace(
            "ERROR lines missing from the script (read them, or add \"- number | reason\"): 1", ""),
            "more is missing than the new line")
        return "all rows follow their lines"

    def compare_with_original() -> str:
        """Somebody sees that a question has become a statement, and corrects it."""
        output = trial.tool("voice_over.py", "compare", "repair.voice", "--cues", "cues.json")
        table = (folder / "repair.voice/comparison.md").read_text(encoding="utf-8")
        expect("#3-6" in table and "a question only in the subtitles" in table, f"nothing was noticed: {output}")
        fixes = folder / "repair.voice/script.fixes.txt"
        fixes.write_text("3-6 | Vous cherchez Morris ? || a question\n9 | rien\n", encoding="utf-8")
        trial.tool("voice_over.py", "correct", "repair.voice", fixes, allowed=(1,))
        script = folder / "repair.voice/script.txt"
        expect(script.read_text(encoding="utf-8") == REPAIRED, "a table with a mistake was used in part")
        fixes.write_text("3-6 | Vous cherchez Morris ? || a question\n", encoding="utf-8")
        trial.tool("voice_over.py", "correct", "repair.voice", fixes)
        expect("\n3-6 | Vous cherchez Morris ?\n" in script.read_text(encoding="utf-8"), "nothing was corrected")
        return "a lost question is found and corrected"

    def judge() -> str:
        """Every sentence that recognition has lost is reported, and the original returns in a long pause."""
        from steps.listening import compare
        from steps.mixing import Mixing, duck_curve
        from steps.script import Sentence
        said = [Sentence(number, number, text, text, 0.0, 0.0) for number, text in enumerate(FRENCH, 1)]
        lost = compare(said, f"{FRENCH[0]} {FRENCH[-1]}")
        expect([number for number, _, _ in lost] == [1, 2, 3, 4], f"lost sentences reported: {lost}")
        curve, stretches = duck_curve({"film_length": 12, "sentences": [
            {"start": 1.0, "end": 10.0, "silent": [[3.0, 3.6], [5.0, 8.0]]}]}, Mixing())
        spoken, short, long = (curve[round(moment * len(curve) / 13)] for moment in (2.0, 3.3, 6.5))
        expect(stretches == 2 and spoken < 0.3 and short < 0.3 and long > 0.9,
               f"the original has the levels {spoken:.2f}, {short:.2f}, {long:.2f}")
        return "nothing lost goes unnoticed; the original returns in long pauses"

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
    trial.step("checking a repaired script", repair)
    trial.step("voice and original side by side", compare_with_original)
    trial.step("a scene that comes back in another film", come_back)
    trial.step("a line added to the subtitles later", renumber)
    trial.step("lost sentences, long pauses", judge)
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
