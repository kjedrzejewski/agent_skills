#!/usr/bin/env python3
"""self_test.py -- goes the whole way from a clip to finished subtitles: does everything work here?

Usage:
  self_test.py                      about a minute; the files are deleted afterwards
  self_test.py --with-speech        also transcribes the clip; may download a speech model
  self_test.py --keep trial/        keep all files in this folder
  self_test.py --make-files .       only make the clip that an example task in evals/ uses

Output: one line per step with its time; ✓ works, ✗ does not, – skipped because a program is missing.
Exit code 0 = everything that could be tried works, 1 = something failed.

How it works: two people talk for a quarter of a minute in a generated clip with English subtitles in the
picture. One line is spoken without a subtitle, and there is a sign on a wall. The tools have to find the
text again; a German translation prepared in advance takes the place of the translator.
"""
import argparse
import re
from pathlib import Path

from common.languages import language, words
from common.requirements import module_state
from common.sample import HARD_LINES, SIGN, SLIDE, make_hard_lines, make_scene, make_slide, voices
from common.sounds import LIBRARY
from common.subtitles import Subtitle, read_subtitles, write_srt
from common.system import helpful_library, rerun_with, setup_console
from common.trial import Trial, expect

ONLY_SPOKEN = 4                         # "Did he leave a letter?" gets no subtitle in the picture
REGION = "5%:84%:90%:15%"               # where the subtitles are
GERMAN = {
    "Good evening. Is this the lighthouse?": "Guten Abend. Ist das der Leuchtturm?",
    "It was, once. Come in, it is raining.": "Das war er einmal. Kommen Sie herein, es regnet.",
    "I am looking for Captain Morris.": "Ich suche Kapitän Morris.",
    "He left at half past nine.": "Er ist um halb zehn gegangen.",
    "Did he leave a letter?": "Hat er einen Brief hinterlassen?",
    "No letter. Only this key.": "Keinen Brief. Nur diesen Schlüssel.",
    SIGN: "HAFENAMT",
}
CARD = ["LEUCHTTURM VON MORRIS",                            # broken by the translator into too many lines
        "Erbaut im Jahr 1843 auf einem Felsen vor der Küste, eine Stunde vom Hafen.",
        "Der letzte Wärter ging im Herbst 1971.", "Seitdem brennt das Licht von selbst,",
        "und niemand weiß, wer den Schlüssel hat.", "Besucher sind willkommen, wenn es nicht regnet."]
GLOSSARY = """| en | de | notes |
|---|---|---|
| lighthouse (building; not the club) | Leuchtturm (Mz. Leuchttürme; nie \"Leuchtfeuer\") | official |
| Captain Morris | Käpt'n Morris | |
"""


SONG = {"Row, row, row your boat": "Rudre, rudre, rudre dein Boot",
        "gently down the stream": "sanft den Bach hinab",
        "Are you coming?": "Kommst du?"}                     # the last line is dialogue


def same_words(a: str, b: str) -> bool:
    return words(a) == words(b)


def text_reader() -> bool:
    """Whether any program that reads text from pictures is installed."""
    from ocr import available
    return bool(available([language("en")]))


def run_steps(trial: Trial, with_speech: bool) -> None:
    folder = trial.folder
    scene: dict = {}
    no_reader = None if text_reader() else "neither Vision nor PaddleOCR is here"
    no_speech = (None if with_speech else "use --with-speech") or (
        None if voices("en") else "no English voice in this system") or (
        None if module_state("whisper", "whisper") else "openai-whisper is missing")

    def make_clip() -> None:
        scene.update(make_scene(folder, only_spoken=(ONLY_SPOKEN,)))

    def read_subtitles_from_picture() -> str:
        trial.tool("read_burned_subtitles.py", "scene.mp4", "--region", REGION, "--lang", "en", "-o", "read.srt")
        found = read_subtitles(folder / "read.srt")
        expected = [line for line in scene["lines"] if line["subtitle"]]
        right = sum(any(same_words(f.text, line["text"]) and abs(f.start - line["start"]) < 0.1
                        for f in found) for line in expected)
        expect(right == len(expected), f"only {right} of {len(expected)} subtitles read correctly")
        return f"{right} of {len(expected)} subtitles, text and time right"

    def read_hard_lines() -> str:
        make_hard_lines(folder / "hard.mp4")
        trial.tool("read_burned_subtitles.py", "hard.mp4", "--region", REGION, "--lang", "en", "-o", "hard.srt")
        found = read_subtitles(folder / "hard.srt")
        for start, end, text, _ in HARD_LINES:
            here = [f for f in found if same_words(f.text, text) and abs(f.start - start) < 0.1]
            expect(len(here) == 1, f"\"{text}\" at {start} s was found {len(here)} times")
        expect(len(found) == len(HARD_LINES), f"{len(found)} subtitles instead of {len(HARD_LINES)}")
        return "a repeated one, a pale one, one over a cut"

    def read_sign() -> None:
        trial.tool("read_screen_text.py", "scene.mp4", "--lang", "en", "--skip", REGION, "-o", "screen")
        found = (folder / "screen.md").read_text(encoding="utf-8")
        expect(SIGN in found, f"the sign \"{SIGN}\" was not found")

    def read_slide() -> str:
        make_slide(folder / "slide.mp4")
        trial.tool("read_screen_text.py", "slide.mp4", "--lang", "en", "-o", "slide")
        rows = (folder / "slide.md").read_text(encoding="utf-8")
        for start, text in SLIDE:
            expect(re.search(rf"\| ~?0:0{start:.2f}–.*{text}", rows) is not None,
                   f"\"{text}\", which appears at {start} s, was not found there")
        return "every line from its first frame"

    def transcribe() -> str:
        trial.tool("transcribe.py", "scene.mp4", "--lang", "en", "-o", "speech.srt")
        heard = words(" ".join(s.text for s in read_subtitles(folder / "speech.srt")))
        expect("letter" in heard and "lighthouse" in heard, "the spoken lines were not recognised")
        output = trial.tool("cues.py", "gaps", "cues.json", "--against", "speech.srt")
        expect("leave a letter" in output, "the line without a subtitle was not reported")
        return "finds the line that has no subtitle"

    def canonical_text() -> str:
        source = folder / "read.srt"
        if not source.exists():                             # no text reader: go on with the known text
            write_srt(source, [Subtitle(line["start"], line["end"], line["text"]) for line in scene["lines"]
                               if line["subtitle"]])
        trial.tool("cues.py", "create", "-o", "cues.json", "--base", "read.srt", "--lang", "en",
                   "--video", "scene.mp4")
        return f"{sum(line['subtitle'] for line in scene['lines'])} cues"

    def compare_with_speech() -> str:
        """The words of a cue are heard, although the transcript puts them into one long segment."""
        for name, start in (("long.srt", 27), ("heard.srt", 9)):
            write_srt(folder / name, [Subtitle(1, 3, "Where is everybody?"), Subtitle(start, 29, "We have to go now.")])
        trial.tool("cues.py", "create", "-o", "long.json", "--base", "long.srt", "--lang", "en")
        output = trial.tool("cues.py", "gaps", "long.json", "--against", "heard.srt")
        expect("what is heard): none" in output, f"words heard at the right time count as different: {output}")
        return "finds words inside a long segment"

    def compare_by_sound() -> str:
        """Characters that only sound the same are no difference, other words are."""
        write_srt(folder / "film.zh.srt", [Subtitle(1, 3, "张伟快跑"), Subtitle(4, 6, "今天天气很好")])
        write_srt(folder / "heard.zh.srt", [Subtitle(1, 3, "章偉快跑"), Subtitle(4, 6, "明早吃什么呢")])
        trial.tool("cues.py", "create", "-o", "zh.json", "--base", "film.zh.srt", "--lang", "zh")
        output = trial.tool("cues.py", "gaps", "zh.json", "--against", "heard.zh.srt")
        expect("what is heard): 1\n  #2" in output, f"unexpected differences: {output}")
        return "the same sound in other characters is no difference"

    def spell_names() -> str:
        """Which places of a transcript are heard again because of a name, and which answer is accepted."""
        from common.speech import Segment, Word
        from speech.spelling import misspelled, names_in, says_the_same

        def said(*texts: str) -> list[Segment]:
            return [Segment(5 * i, 5 * i + 4, text, 1.0, [Word(text, 5 * i, 5 * i + 4, 1.0)])
                    for i, text in enumerate(texts)]
        names = names_in("This is a film about people in a lighthouse. Lucía, Captain Morris")
        first = said("Lu Cia is at the harbour.", "Captain Maurice has left.", "Nobody answered.")
        second = said("Lucía is at the harbour.", "Captain Morris has left.", "Nobody answered.")
        expect(names == ["Lucía", "Captain Morris"], f"names in the prompt: {names}")
        expect(names_in("これは映画です。アレクサンダー、健二") == ["これは映画です", "アレクサンダー", "健二"], "Japanese names")
        for part in (first[:1], first[1:2]):
            expect(misspelled(part, names, None, None) == [part], f"not noticed: {part[0].text}")
        expect(misspelled(first[::-1], names, None, None) == [first], "segments have to be in order of time")
        expect(not misspelled(second, names, None, None), "names that are right are heard again")
        expect(says_the_same(first, second, None), "a better spelling was refused")
        expect(not says_the_same(first, second[:2], None), "an answer without the last sentence was accepted")
        return "names are corrected, no sentence gets lost"

    def add_what_is_missing() -> str:
        line, sign = scene["lines"][ONLY_SPOKEN], scene["sign"]
        rows = ["# add", f"{line['start']} | {line['end']} | dialogue | {line['text']}",
                f"{sign['start']} | {sign['end']} | sign | {sign['text']}", ""]
        (folder / "fixes.txt").write_text("\n".join(rows), encoding="utf-8")
        trial.tool("cues.py", "fix", "cues.json", "fixes.txt")
        trial.tool("cues.py", "number", "cues.json")
        return "one line and the sign"

    def translate() -> str:
        trial.tool("translation.py", "blocks", "cues.json", "--targets", "de", "-o", "translation")
        block = (folder / "translation/T01.md").read_text(encoding="utf-8")
        rows = []
        for number, text in re.findall(r"^#(\d+) (.+)$", block, re.M):
            line = text.split("‖")[0]
            german = next((own for english, own in GERMAN.items() if same_words(english, line)), None)
            expect(german is not None, f"unexpected line in the block: {text}")
            rows.append(f"{number} | {german}")
        result = folder / "translation/T01.result.txt"
        result.write_text("\n".join(["# de", *rows, ""]), encoding="utf-8")
        for name in ("._T01.result.txt", "._own.fixes.txt"):            # some systems leave such files behind
            (folder / "translation" / name).write_bytes(b"\x00\x05\x16\x07")
        trial.tool("translation.py", "assemble", "cues.json", "translation", "--base", "scene")
        expect(len(read_subtitles(folder / "scene.de.srt")) == len(GERMAN), "a cue is missing")
        return f"{len(rows)} cues assembled"

    def bring_back_song() -> str:
        """A song translated for an earlier film comes back. Dialogue with the same words is only a hint."""
        for name, texts, start in (("old.en", SONG, 1), ("old.de", SONG.values(), 1), ("new.en", SONG, 21)):
            write_srt(folder / f"{name}.srt", [Subtitle(start + 3 * i, start + 3 * i + 2, text)
                                               for i, text in enumerate(texts)])
        (folder / "song.fixes.txt").write_text("# fields\n1-2 | kind=song\n", encoding="utf-8")
        trial.tool("cues.py", "create", "-o", "song.json", "--base", "new.en.srt", "--lang", "en")
        trial.tool("cues.py", "fix", "song.json", "song.fixes.txt")
        trial.tool("translation.py", "blocks", "song.json", "--targets", "de", "-o", "song",
                   "--memory", "old.en.srt:old.de.srt")
        status = trial.tool("translation.py", "status", "song")
        expect("missing de 3" in status, f"not only the dialogue is left to translate: {status}")
        (folder / "song/T01.result.txt").write_text("# de\n3 | Kommen Sie?\n", encoding="utf-8")
        trial.tool("translation.py", "assemble", "song.json", "song", "--base", "song")
        found = [subtitle.text for subtitle in read_subtitles(folder / "song.de.srt")]
        expect(found == [*list(SONG.values())[:2], "Kommen Sie?"], f"unexpected subtitles: {found}")
        return "its translation is taken over"

    def lay_out_card() -> str:
        write_srt(folder / "card.srt", [Subtitle(1, 9, "THE LIGHTHOUSE")])
        (folder / "card.fixes.txt").write_text("# fields\n1 | kind=card\n", encoding="utf-8")
        trial.tool("cues.py", "create", "-o", "card.json", "--base", "card.srt", "--lang", "en")
        trial.tool("cues.py", "fix", "card.json", "card.fixes.txt")
        trial.tool("translation.py", "blocks", "card.json", "--targets", "de", "-o", "card")
        (folder / "card/T01.result.txt").write_text("# de\n1 | " + "\\n".join(CARD) + "\n", encoding="utf-8")
        trial.tool("translation.py", "assemble", "card.json", "card", "--base", "card")
        lines = read_subtitles(folder / "card.de.srt")[0].text.split("\n")
        expect(lines[0] == CARD[0] and len(lines) <= 4, f"{len(lines)} lines: {' / '.join(lines)}")
        return f"{len(CARD)} lines became {len(lines)}"

    def check_names() -> str:
        (folder / "glossary.md").write_text(GLOSSARY, encoding="utf-8")
        output = trial.tool("glossary.py", "check", "--source", "scene.en.checked.srt", "--translation",
                            "scene.de.srt", "--glossary", "glossary.md", allowed=(1,))
        expect("Captain Morris" in output and "1 of them need" in output, f"unexpected report: {output}")
        return "finds the name that is not as agreed"

    def final_check() -> None:
        trial.tool("check_subtitles.py", "scene.de.srt", "--lang", "de", "--source", "scene.en.checked.srt",
                   "--cues", "cues.json", "--video", "scene.mp4")

    def style() -> None:
        trial.tool("style.py", "make", "cues.json", "scene.de.srt", "--lang", "de", "--version", "both",
                   "-o", "scene.de.ass")

    trial.step("making the test clip", make_clip)
    trial.step("looking at what the clip offers",
               lambda: trial.tool("inspect_source.py", "scene.mp4", "--lang", "en") and None)
    trial.step("reading subtitles from the picture", read_subtitles_from_picture, missing=no_reader)
    trial.step("reading lines that are easily overlooked", read_hard_lines, missing=no_reader)
    trial.step("reading the sign", read_sign, missing=no_reader)
    trial.step("reading a slide that fills with text", read_slide, missing=no_reader)
    trial.step("building the canonical text", canonical_text)
    trial.step("transcribing speech", transcribe, missing=no_speech)
    trial.step("comparing with a transcript", compare_with_speech)
    trial.step("comparing Chinese by its sound", compare_by_sound,
               missing=None if helpful_library(LIBRARY) else f"{LIBRARY} is not here")
    trial.step("names in a transcript", spell_names)
    trial.step("adding what is missing", add_what_is_missing)
    trial.step("blocks for the translator, assembling", translate)
    trial.step("a song that was translated before", bring_back_song)
    trial.step("a card with many lines", lay_out_card)
    trial.step("names against the glossary", check_names)
    trial.step("final check", final_check)
    trial.step("styled subtitles", style)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--with-speech", action="store_true", help="also try speech recognition")
    parser.add_argument("--keep", metavar="FOLDER", help="keep all files in this folder")
    parser.add_argument("--make-files", metavar="FOLDER", help="only make the clip, for the tasks in evals/")
    options = parser.parse_args()
    rerun_with("PIL", how_to_install="Install it with: python3 -m pip install numpy pillow")
    if options.make_files:
        make_scene(Path(options.make_files), only_spoken=(ONLY_SPOKEN,))
        return 0
    trial = Trial("From a clip to subtitles in a new language", options.keep)
    run_steps(trial, options.with_speech)
    return trial.finish()


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
