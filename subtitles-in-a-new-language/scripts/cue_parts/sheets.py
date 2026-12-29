"""sheets.py -- tables and pictures from which a person or an agent finds out who speaks.

For every block of cues: S01.md (text, transcript, pitch) and S01_1.jpg… (a picture from the middle of each
cue). Neighbouring cues of one shot share a picture, so there is less to look at. The film is decoded in a few
long stretches: jumping to every cue separately would take many times longer, above all in 4K.
"""
from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from common.languages import words
from common.media import clock, frames, video_info
from common.system import Progress, write_file

from .cue_file import as_field

WIDTH = 640                 # px; faces are still easy to recognise
COLUMNS, ROWS = 3, 5        # pictures on one sheet
SAME_SHOT = 7               # two pictures whose brightness differs less than this (of 255) are one shot
MOST_ON_PICTURE = 6         # …but a long shot gets a new picture after this many cues
PER_SECOND = 5              # pictures looked at in every second of the film
WORTH_SEEKING = 20          # s; a longer pause between cues is jumped over instead of decoded
LABEL_SIZE = 26

TONES = """calm, warmly, gently, cheerful, amused, excited, curious, surprised, relieved, proud, solemn,
  determined, commanding, urgent, shouting, angry, frustrated, menacing, coldly, sarcastic, mockingly,
  envious, worried, nervous, cautiously, fearful, desperate, pleading, apologetic, sad, tired, weakly,
  in pain, bored, whispers"""

INSTRUCTIONS = f"""\
Who says each cue, to whom, and how? Write the answer to {{name}}.result.txt next to this file:

    # speakers
    12 | Kenji | m | Aya (f) | worried |
    13-15 | Aya | f | Kenji (m) | calm | voice from outside the picture
    # text
    14 | corrected text, only where a picture shows that the text in the table is wrong
    # notes
    doubts, and texts in the picture that the table lacks

{{pictures}}
- Fields of a row: number or range | speaker | m, f or ? | to whom | tone | note. Those at the end may be
  left out. Every cue that is spoken needs a row.
- What is said decides first (names, forms of address, who answers whom), then the picture, then the pitch.
- Speaker: the same person always under the same name; "?" if it cannot be known. A narrator is "narrator".
- To whom: a name with (m) or (f), "everyone", "self" for thoughts, or empty.
- Tone: empty when neutral, otherwise for example
  {TONES}.
- [sign], [name] and so on: text from the picture. It needs no row, but a name caption says who is there.
- Text: \\n is a line break.
- Transcript: what speech recognition heard; = the same words, " the same as in the row above, - nothing.
- Pitch in Hz: men mostly 85-165, women and children mostly 165-300; shouting raises it, music disturbs it.
"""


@dataclass
class Tile:
    """One picture of a sheet with the numbers of the cues it stands for."""
    picture: np.ndarray
    numbers: list[int]

    @property
    def label(self) -> str:
        """"#12-14", or "#4, 13, 5" when cues have been added and not yet numbered again."""
        first, last = self.numbers[0], self.numbers[-1]
        if len(self.numbers) > 1 and self.numbers == list(range(first, last + 1)):
            return f"#{first}-{last}"
        return "#" + ", ".join(map(str, self.numbers))


# ---------------------------------------------------------------- the table

def _heard(cue: dict, previous: str) -> str:
    """The transcript column; what adds nothing is shortened to one sign."""
    heard = cue.get("sources", {}).get("asr", "")
    if not heard:
        return "-"
    if words(heard) == words(cue["text"]):
        return "="
    return '"' if heard == previous else heard


def table_of(cues: list[dict]) -> str:
    """Rows "#n | time | text | transcript | pitch"."""
    rows = ["#n | time | text | transcript | pitch", "---|---|---|---|---"]
    previous = ""
    for cue in cues:
        kind = "" if cue["kind"] == "dialogue" else f"[{cue['kind']}] "
        voice = "[from a device] " if cue.get("device") else ""
        text = f"{kind}{voice}{as_field(cue['text'])}".replace("|", "\\|")
        heard = _heard(cue, previous).replace("|", "\\|")
        times = f"{clock(cue['start'], 1)}-{clock(cue['end'], 1)}"
        rows.append(f"#{cue['n']} | {times} | {text} | {heard} | {cue.get('f0', '-')}")
        previous = cue.get("sources", {}).get("asr", "")
    return "\n".join(rows) + "\n"


# ---------------------------------------------------------------- pictures

def _stretches(times: list[float]) -> list[list[float]]:
    """Moments that are close enough to be reached by decoding on."""
    result: list[list[float]] = []
    for time in times:
        if result and time - result[-1][-1] <= WORTH_SEEKING:
            result[-1].append(time)
        else:
            result.append([time])
    return result


def _pictures_at(film: Path, times: list[float], region: tuple | None, size: tuple[int, int],
                 seen: Callable[[], None]) -> list[np.ndarray]:
    """The picture at every moment; the times have to be sorted."""
    result: list[np.ndarray] = []
    half_step = 0.5 / PER_SECOND
    for stretch in _stretches(times):
        waiting = list(stretch)
        for time, picture in frames(film, stretch[0], stretch[-1] + 3 * half_step, PER_SECOND, region, size):
            while waiting and time >= waiting[0] - half_step:
                result.append(picture)
                waiting.pop(0)
                seen()
            if not waiting:
                break
        for _ in waiting:                                   # the film ends before the last cues
            result.append(np.zeros((size[1], size[0], 3), np.uint8))
            seen()
    return result


def _tiles(cues: list[dict], pictures: list[np.ndarray]) -> list[Tile]:
    """One tile per shot: cues whose pictures hardly differ are put together."""
    tiles: list[Tile] = []
    previous = None
    for cue, picture in zip(cues, pictures):
        small = picture[::8, ::8].astype(np.int16)
        same_shot = previous is not None and np.abs(small - previous).mean() < SAME_SHOT
        if same_shot and len(tiles[-1].numbers) < MOST_ON_PICTURE:
            tiles[-1].numbers.append(cue["n"])
        else:
            tiles.append(Tile(picture, [cue["n"]]))
        previous = small
    return tiles


def _draw_sheet(tiles: list[Tile], path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.load_default(LABEL_SIZE)
    height, width = tiles[0].picture.shape[:2]
    rows = -(-len(tiles) // COLUMNS)
    sheet = Image.new("RGB", (width * COLUMNS, height * rows), (40, 40, 40))
    draw = ImageDraw.Draw(sheet)
    for i, tile in enumerate(tiles):
        x, y = i % COLUMNS * width, i // COLUMNS * height
        sheet.paste(Image.fromarray(tile.picture), (x, y))
        left, top, right, bottom = draw.textbbox((x + 6, y + 3), tile.label, font=font)
        draw.rectangle([x, y, right + 6, bottom + 5], fill="black")
        draw.text((x + 6, y + 3), tile.label, font=font, fill="yellow")
    sheet.save(path, quality=88)


# ---------------------------------------------------------------- blocks

def _write_block(name: str, cues: list[dict], folder: Path, film: Path | None, region: tuple | None,
                 size: tuple[int, int], seen: Callable[[], None]) -> str:
    """Write the table and the sheets of one block; returns a line for the user. The table is written last,
    so when it exists, the block is complete."""
    table, file = table_of(cues), folder / f"{name}.md"
    spoken = [cue for cue in cues if cue["kind"] == "dialogue"]
    title = f"{name}: {len(cues)} cues, {clock(cues[0]['start'])}-{clock(cues[-1]['end'])}"
    origin = "There are no pictures, because cues.json does not name the film."
    if film:
        origin = f"Pictures from {film.name}" + (f", region {':'.join(map(str, region))}" if region else "")
    present = file.read_text(encoding="utf-8") if file.exists() else ""
    if origin in present and present.endswith(table):
        for _ in spoken:
            seen()
        return f"{title}, done before"
    for old in folder.glob(f"{name}_*.jpg"):
        old.unlink()
    names = []
    if film and spoken:
        middles = [(cue["start"] + cue["end"]) / 2 for cue in spoken]
        tiles = _tiles(spoken, _pictures_at(film, middles, region, size, seen))
        for start in range(0, len(tiles), COLUMNS * ROWS):
            names.append(f"{name}_{len(names) + 1}.jpg")
            _draw_sheet(tiles[start:start + COLUMNS * ROWS], folder / names[-1])
    pictures = origin
    if names:
        pictures += (f": {', '.join(names)}\n"
                     f"Each comes from the middle of a cue; #12-14 = several cues in one shot.")
    write_file(file, f"# {title}\n\n{INSTRUCTIONS.format(name=name, pictures=pictures)}\n{table}")
    return f"{title}, pictures: {', '.join(names) or 'none'}"


def write_sheets(cues: list[dict], folder: Path, size: int, film: Path | None,
                 region: tuple | None) -> list[str]:
    """Tables and sheets for all blocks of about `size` cues. Finished blocks are skipped."""
    folder.mkdir(parents=True, exist_ok=True)
    count = max(1, round(len(cues) / size))
    per_block = -(-len(cues) // count)
    blocks = [cues[i:i + per_block] for i in range(0, len(cues), per_block)]
    picture_size = (WIDTH, WIDTH)
    if film:
        info = video_info(film)
        width, height = region[2:] if region else (info.width, info.height)
        picture_size = (WIDTH, round(WIDTH * height / width / 2) * 2)

    progress = Progress("pictures", sum(cue["kind"] == "dialogue" for cue in cues))
    lock, done = threading.Lock(), 0

    def seen() -> None:
        nonlocal done
        with lock:
            done += 1
            progress.update(done)

    def write(item: tuple[int, list[dict]]) -> str:
        number, block = item
        return _write_block(f"S{number:02d}", block, folder, film, region, picture_size, seen)

    at_once = min(4, max(1, (os.cpu_count() or 2) // 2))            # every block runs its own ffmpeg
    with ThreadPoolExecutor(at_once) as pool:
        return list(pool.map(write, enumerate(blocks, 1)))
