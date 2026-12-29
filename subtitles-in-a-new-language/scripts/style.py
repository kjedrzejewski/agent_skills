#!/usr/bin/env python3
"""style.py -- turns translated subtitles into styled ones: colours of speakers, places on the screen, signs.

Usage:
  style.py make cues.json movie.de.srt --lang de -o movie.de.ass
  style.py make cues.json movie.de.srt --lang de -o movie.de.ass --style style.json --version both
  style.py colours cues.json -o style.json               suggests a colour for everybody who talks much
  style.py speakers cues.json --style style.json         who talks to whom, and in which colours
  style.py speakers part1.cues.json part2.cues.json      the same for several films together
"style.py COMMAND --help" lists the options of one command.

Output of "make": ASS files, for MKV and for players that know ASS (mpv, VLC and many others):
  movie.de.ass                everything: dialogue, songs, text from the picture
  movie.de.no-dialogue.ass    only text from the picture and songs, for watching with a voice-over
                              (with --version no-dialogue or both)

How it works: text and times come from the SRT file, the rest from cues.json: who speaks, what is a sign or a
song, where the original stands in the picture. Dialogue goes to the bottom, in the colour of the speaker;
voices from a radio or telephone are in italics; a second person talking at the same time goes to the top.
A text from the picture is placed next to its original on a half-transparent field, never on top of another
text. Colours, sizes, fonts and black bars are set in a style file; assets/style.json holds the defaults and
explains the fields. A single cue can ask for another style in its field "style" (cues.py fix, "# fields").
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from common.languages import language
from common.media import clock
from common.subtitles import read_text
from common.system import fail, setup_console, write_file
from cue_parts.cue_file import load
from styling.ass_file import style_line, write_ass
from styling.layout import SPOKEN, Reserved, arrange
from styling.lines import Typesetter, words_of
from styling.people import suggest_colours, who_talks_to_whom
from styling.picture import look_at, make_screen
from styling.settings import read_settings
from styling.stylist import Stylist
from styling.texts import Text, pair_with_cues

SILENT = ".no-dialogue"         # added to the name of the version without dialogue


# ---------------------------------------------------------------- make

def write_version(path: Path, texts: list[Text], stylist: Stylist, with_dialogue: bool) -> None:
    """Find a place for every subtitle, write the file and say what is in it."""
    everything = [styled for styled in map(stylist.prepare, texts) if styled.lines]
    drawn = [styled for styled in everything if with_dialogue or styled.text.kind != "dialogue"]
    if not drawn:
        print(f"{path} was not written: there is nothing but dialogue.")
        return
    reserved = []                           # places where the film itself shows dialogue and nothing hides it
    for styled in everything:
        is_hidden = with_dialogue and styled.hidden
        if styled.text.kind == "dialogue" and styled.original and not is_hidden:
            reserved.append(Reserved(styled.text.start, styled.text.end, styled.original))
    crowded = arrange([styled.block for styled in drawn], stylist.screen, reserved)

    looks = {name: look for styled in drawn for name, look in stylist.ass_styles(styled).items()}
    typesetter, margin = stylist.typesetter, stylist.screen.height - stylist.usual_bottom
    styles = [style_line(name, look, typesetter.family, typesetter.font_size(look), margin,
                         typesetter.lang.right_to_left) for name, look in sorted(looks.items())]
    write_ass(path, (stylist.screen.width, stylist.screen.height), styles,
              [event for styled in drawn for event in stylist.events(styled)])

    kinds = Counter(styled.text.kind if styled.text.kind in SPOKEN else "from the picture"
                    for styled in drawn)
    print(f"{path}: {len(drawn)} subtitles ({', '.join(f'{n} {kind}' for kind, n in kinds.most_common())})")
    if crowded:
        print("  No free place, so these cover another text: "
              + ", ".join(f"#{block.number} ({clock(block.start, 1)})" for block in crowded[:10]))


def find_film(cues_file: str, document: dict, given: str | None) -> Path | None:
    """The film given with --video, or the one named in cues.json, if it is there. Only its size is needed, so
    the work goes on without it."""
    if given:
        return Path(given) if Path(given).is_file() else fail(f"No such file: {given}")
    named = Path(cues_file).parent / (document.get("video") or "")
    return named if named.is_file() else None


def output_files(output: Path, version: str) -> list[tuple[Path, bool]]:
    """(file, whether it has the dialogue) for the wanted version."""
    silent = output if SILENT in output.name else output.with_name(f"{output.stem}{SILENT}{output.suffix}")
    return {"full": [(output, True)], "no-dialogue": [(silent, False)],
            "both": [(output, True), (silent, False)]}[version]


def report_fonts(typesetter: Typesetter) -> None:
    """Viewers need the fonts too: installed on their computer, or attached to the film."""
    if typesetter.font is None:
        print(f"Font: {typesetter.family}. It is not installed here, so the width of texts is estimated.\n"
              f"Known fonts for this language: {', '.join(typesetter.lang.fonts)}")
    else:
        others = "".join(f"; {family} for {characters[:20]}"
                         for family, characters in typesetter.other_fonts.items())
        print(f"Font: {typesetter.family}{others}")
    if typesetter.without_font:
        print("No font here has these characters, so players will show empty boxes: "
              + " ".join(sorted(typesetter.without_font)))


def make(options: argparse.Namespace) -> int:
    settings, document = read_settings(options.style), load(options.cues)
    lang = language(options.lang)
    original = language(document["language"])
    files = output_files(options.output, options.version)
    if options.version == "both" and lang == original:
        files.pop()
        print("No version without dialogue: in the language of the film it would only repeat the picture.")
    for path, _ in files:
        if path.exists() and not options.overwrite:
            fail(f"{path} exists already; choose another name or add --overwrite")
    texts = pair_with_cues(options.subtitles, document["cues"])
    film = find_film(options.cues, document, options.video)
    if not film:
        print("The film was not found, so a picture of 16:9 is assumed. --video movie.mkv names it.")
    screen = make_screen(settings, look_at(film) if film else None, document["cues"])
    typesetter = Typesetter(lang, original, settings.font, settings.letter_size.get(lang.script, 1.0),
                            "".join(words_of(text.text) for text in texts))
    stylist = Stylist(settings, screen, typesetter, [text.cue for text in texts])
    for path, with_dialogue in files:
        write_version(path, texts, stylist, with_dialogue)
    report_fonts(typesetter)
    return 0


# ---------------------------------------------------------------- speakers, colours

def speakers(options: argparse.Namespace) -> int:
    films = [load(path)["cues"] for path in options.cues]
    print(who_talks_to_whom(films, read_settings(options.style), options.least))
    return 0


def colours(options: argparse.Namespace) -> int:
    """Add suggested colours to the style file. Whatever it says already stays."""
    films = [load(path)["cues"] for path in options.cues]
    own = options.output if options.output.exists() else None
    settings = read_settings(own)
    suggested = suggest_colours(films, settings, options.least)
    new = {name: colour for name, colour in suggested.items() if name not in settings.speakers}
    data = json.loads(read_text(own)) if own else {}
    data["speakers"] = {**data.get("speakers", {}), **new}
    write_file(options.output, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(f"{options.output}: {len(new)} new colours" + (f", {len(settings.speakers)} kept" if own else ""))
    for name, colour in new.items():
        print(f"  {colour}  {name}")
    return 0


# ---------------------------------------------------------------- the program

def parse_arguments() -> argparse.Namespace:
    as_written = argparse.RawDescriptionHelpFormatter
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=as_written)
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    command = commands.add_parser("make", help="write styled subtitles")
    command.add_argument("cues", help="cues.json")
    command.add_argument("subtitles", help="the translation, an SRT file")
    command.add_argument("--lang", required=True, help="language of the translation, e.g. de")
    command.add_argument("-o", "--output", required=True, type=Path, metavar="FILE", help="ASS file to write")
    command.add_argument("--style", metavar="FILE", help="your style file (default: assets/style.json)")
    command.add_argument("--version", choices=("full", "no-dialogue", "both"), default="full",
                         help="everything, songs and texts from the picture only, or both (default: full)")
    command.add_argument("--video", metavar="FILE", help="the film, if cues.json does not name it")
    command.add_argument("--overwrite", action="store_true", help="replace files that exist already")
    command.set_defaults(run=make)

    command = commands.add_parser("speakers", help="show who talks to whom, and in which colours")
    command.add_argument("cues", nargs="+", help="cues.json of one or more films")
    command.add_argument("--style", metavar="FILE", help="your style file")
    command.add_argument("--least", type=int, default=4, metavar="N",
                         help="leave out people with fewer lines (default 4)")
    command.set_defaults(run=speakers)

    command = commands.add_parser("colours", help="suggest colours for the speakers")
    command.add_argument("cues", nargs="+", help="cues.json of one or more films")
    command.add_argument("-o", "--output", required=True, type=Path, metavar="FILE",
                         help="style file; one that exists is completed, and its colours stay")
    command.add_argument("--least", type=int, metavar="N",
                         help="lines somebody needs to get a colour (default: 10, in short films fewer)")
    command.set_defaults(run=colours)
    return parser.parse_args()


def main() -> int:
    options = parse_arguments()
    return options.run(options)


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
