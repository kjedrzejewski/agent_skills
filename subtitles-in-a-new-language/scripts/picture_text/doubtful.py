"""doubtful.py -- the list of places worth a look, with sheets of their pictures."""
from __future__ import annotations

from pathlib import Path

from common.media import clock
from common.system import write_file

from .found import from_png

ROWS = 14                   # pictures on one sheet; more are hard to read when the sheet is shown reduced
WIDTH = 1500                # px of the whole sheet
LABEL_WIDTH = 230           # px; room for the number and the time
HIGHEST = 200               # px; a higher picture is reduced


def write_doubtful(srt: Path, places: list[dict]) -> Path | None:
    """Write movie.ja.doubtful.md and movie.ja.doubtful_01.png… for these subtitles; None if there are none.

    Each place has n, start, text, doubts, readers and picture (PNG)."""
    name = srt.with_suffix("").name
    listing = srt.with_name(f"{name}.doubtful.md")
    for old in srt.parent.iterdir():
        if old == listing or (old.name.startswith(f"{name}.doubtful_") and old.suffix == ".png"):
            old.unlink()
    if not places:
        return None
    for first in range(0, len(places), ROWS):
        _draw_sheet(places[first:first + ROWS], srt.with_name(f"{name}.doubtful_{first // ROWS + 1:02d}.png"))
    rows = []
    for index, place in enumerate(places):
        cells = (place["n"], clock(place["start"], 1), _cell(place["text"]) or "nothing", "; ".join(place["doubts"]),
                 _what_was_seen(place["readers"]), f"{index // ROWS + 1:02d}")
        rows.append(f"| {' | '.join(map(str, cells))} |\n")
    return write_file(listing, _introduction(srt.name, name) + "".join(rows))


def _introduction(srt_name: str, name: str) -> str:
    return (f"# Places worth a look: {srt_name}\n\n"
            f"Compare every row with its picture on the sheet ({name}.doubtful_NN.png). Write corrections to "
            f"`{name}.fixes.txt`, one per line:\n\n"
            "```\n"
            "number | correct text        (\\n = line break; the same text = checked, it is right)\n"
            "number |                     (no text = delete the subtitle)\n"
            "```\n\n"
            "Then run the same command with `--apply-fixes`.\n\n"
            "| number | time | written now | why | what the readers saw | sheet |\n"
            "|---|---|---|---|---|---|\n")


def _what_was_seen(readers: list[dict]) -> str:
    """Every different reading once, with those who saw it: "vision average ×1 (0.50): text"."""
    seen: dict[str, list[str]] = {}
    for said in readers:
        who = f"{said['reader']} {said['source']} ({said['confidence']:.2f})"
        seen.setdefault(said["text"], []).append(who)
    return "; ".join(f"{', '.join(who)}: {_cell(text) or 'nothing'}" for text, who in seen.items())


def _cell(text: str) -> str:
    """Text safe for one cell of a table."""
    return text.replace("\n", "\\n").replace("|", "\\|")


def _draw_sheet(places: list[dict], path: Path) -> None:
    """The pictures one under another, each with its number and time on the left."""
    from PIL import Image, ImageDraw
    pictures = []
    for place in places:
        picture = Image.fromarray(from_png(place["picture"])).convert("RGB")
        picture.thumbnail((WIDTH - LABEL_WIDTH, HIGHEST))
        pictures.append(picture)
    sheet = Image.new("RGB", (WIDTH, sum(picture.height + 8 for picture in pictures)), (60, 60, 60))
    draw = ImageDraw.Draw(sheet)
    top = 4
    for place, picture in zip(places, pictures):
        sheet.paste(picture, (LABEL_WIDTH, top))
        middle = top + picture.height // 2
        draw.text((10, middle), f"#{place['n']}", font=_font(30), fill="white", anchor="lm")
        time = clock(place["start"], 1)
        draw.text((LABEL_WIDTH - 10, middle), time, font=_font(22), fill="silver", anchor="rm")
        top += picture.height + 8
    sheet.save(path)


def _font(size: int):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size)
    except TypeError:                               # Pillow older than 10.1 has one size only
        return ImageFont.load_default()
