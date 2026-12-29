#!/usr/bin/env python3
"""preview_subtitles.py -- pictures of a film with its subtitles, drawn by a real player.

Usage:
  preview_subtitles.py movie.mkv movie.de.ass -o preview.png                      a dozen telling moments
  preview_subtitles.py movie.mkv movie.de.ass 1:23.5 4:05 12:30 -o preview.png    these moments
  preview_subtitles.py movie.mkv 0:s:1 83.5 --width 1920 -o large.png             second subtitle track, large
  preview_subtitles.py movie.mkv movie.th.ass --font NotoSansThai-Regular.ttf -o preview.png

Output: a PNG or JPEG sheet, depending on the file name. The label above each picture is its time. The program
also says which fonts the player used, and which characters it found in no font (they show as empty boxes).

How it works: the wanted pictures are taken from the film and put into a short clip, together with the
subtitles of those moments. VLC draws the subtitles into the clip without opening a window, so positions,
colours, fades and overlaps are those the viewer will see. SRT and VTT have no look of their own; they are
shown in the usual one, white with a thin black edge. Without given moments the program chooses them: the
first and the last subtitle, the most texts at once, the longest text of every style.
"""
from __future__ import annotations

import argparse
import io
import re
import subprocess
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from common.interleaving import contents_of, misplaced, waiting
from common.languages import text_length
from common.media import (clock, frames, hwaccel_args, parse_region, parse_time, picture_shape, streams, tool,
                          video_info)
from common.requirements import vlc
from common.subtitles import Subtitle, ass_time, read_subtitles, read_text, write_srt
from common.system import SYSTEM, Progress, fail, rerun_with, safe_workers, setup_console, write_file

LONG_SIDE = 1920                # size of the clip, so that subtitles are drawn as sharply as on a screen
CHOSEN_MOMENTS = 12             # how many moments the program chooses by itself
AT_ONCE = 24                    # pictures drawn in one go; each takes 12 MB of memory
MOST_DECODERS = 4               # films read at the same time, one for each wanted picture...
DECODER_GB = 1.0                # ...with the memory one needs for a 4K film

STEP = 0.5                      # seconds between the pictures of the clip
LONGEST = 20.0                  # at most this many seconds of the film before and after a wanted moment
QUICK_STEP = 0.04               # seconds between pictures at the beginning and at the end of the clip
WARM_UPS = (50, 500)            # pictures at the beginning, while the player gets its fonts ready
TRAILING = 10                   # pictures at the end, because a player may lose the last ones
QUEUE = 15                      # invisible lines before each wanted moment; see add_queue
TICK = 0.01                     # seconds, the smallest step of time in an ASS file
BYTES_PER_PIXEL = 1.5           # in the clip, at most
CLIP, DRAWN = "clip.mkv", "drawn.ts"

BACKGROUND, LABEL_COLOUR = (32, 32, 32), (255, 220, 60)
MARGIN = 4                      # pixels between the pictures of the sheet


# ---------------------------------------------------------------- which subtitles and which moments

def as_ass(video: str, wanted: str, folder: Path) -> Path:
    """The subtitles as an ASS file: from a file, or from a track of the film such as "0:s:1"."""
    result = folder / "original.ass"
    if re.fullmatch(r"(?:0:)?s:\d+", wanted):
        tracks, number = streams(video, "subtitle"), int(wanted.rsplit(":", 1)[1])
        if number >= len(tracks):
            fail(f"{video} has {len(tracks)} subtitle tracks, so there is no {wanted} (the first is 0:s:0)")
        codec = tracks[number].get("codec_name", "?")
        if codec in ("hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle"):
            fail(f"{wanted} consists of pictures ({codec}), not of text; every player shows them as they are")
        print(f"Reading {wanted}; in a large film this takes a while", flush=True)
        source = ["-i", str(Path(video).resolve()), "-map", f"0:s:{number}",
                  "-c:s", "copy" if codec in ("ass", "ssa") else "ass"]
    elif Path(wanted).is_file() and re.search(r"^Dialogue:", read_text(wanted), re.M):
        return Path(wanted)
    else:
        source = ["-i", str(write_srt(folder / "original.srt", read_subtitles(wanted)))]
    in_folder(folder, [tool("ffmpeg"), "-v", "error", "-nostdin", "-y", *source, str(result)], seconds=3600)
    return result


def telling_moments(subtitles: list[Subtitle], count: int) -> list[float]:
    """Moments that show the most: the first and last subtitle, the most texts at once, every style."""
    def middle(subtitle: Subtitle) -> float:
        return (subtitle.start + subtitle.end) / 2

    def at_once(subtitle: Subtitle) -> int:
        return sum(other.start < middle(subtitle) < other.end for other in subtitles)

    by_style = defaultdict(list)
    for subtitle in subtitles:
        by_style[subtitle.style].append(subtitle)
    rare_first = sorted(by_style.values(), key=len)
    longest = [max(group, key=lambda s: text_length(s.text)) for group in rare_first]
    evenly = [subtitles[(2 * i + 1) * len(subtitles) // (2 * count)] for i in range(count)]
    chosen: list[float] = []
    for subtitle in [subtitles[0], subtitles[-1], max(subtitles, key=at_once), *longest, *evenly]:
        if len(chosen) < count and all(abs(middle(subtitle) - moment) > 0.5 for moment in chosen):
            chosen.append(round(middle(subtitle), 2))
    return sorted(chosen)


# ---------------------------------------------------------------- pictures of the film

def displayed_size(video: str, long_side: int) -> tuple[int, int]:
    """Size of the picture as a player shows it, with even numbers, as most encoders want them."""
    shape = picture_shape(video)
    width, height = shape.width * shape.pixel, shape.height
    scale = long_side / max(width, height)
    return 2 * round(width * scale / 2), 2 * round(height * scale / 2)


def pictures_at(video: str, moments: list[float], size: tuple[int, int]) -> list["object"]:
    """The picture on the screen at each moment."""
    def picture(moment: float) -> "object":
        found = next(frames(video, moment, moment + 1, fps=1, size=size), None)
        return found[1] if found else fail(f"The film has no picture at {clock(moment, 2)}")

    duration = video_info(video).duration
    outside = [clock(moment, 2) for moment in moments if not 0 <= moment < duration]
    if outside:
        fail(f"The film is {clock(duration, 2)} long, so there is no picture at {', '.join(outside)}")
    hwaccel_args(video)                         # the trial of the decoder chip runs once, not in every thread
    with ThreadPoolExecutor(safe_workers(DECODER_GB, MOST_DECODERS)) as pool:
        return list(pool.map(picture, moments))


# ---------------------------------------------------------------- the clip

@dataclass
class Scene:
    """The part of the clip that belongs to one wanted moment."""
    moment: float               # time in the film
    start: float                # times in the clip: where the part begins...
    shown: float                # ...the wanted moment...
    end: float                  # ...and where the part ends
    has_text: bool              # whether a subtitle is visible at the wanted moment

    def times(self, start: float, end: float) -> tuple[float, float] | None:
        """When a subtitle of the film is visible in this part of the clip; None if it is not."""
        delay = self.shown - self.moment
        begins, ends = max(self.start, start + delay), min(self.end, end + delay)
        if start <= self.moment + TICK / 2:
            begins = min(begins, self.shown - (QUEUE + 1) * TICK)       # before the lines of add_queue
        return (begins, ends) if begins < ends else None


def plan_scenes(moments: list[float], subtitles: list[Subtitle], start: float) -> list[Scene]:
    """One part after another. Each contains the whole life of the subtitles visible at its moment, so that
    fades, movements and texts pushed aside by others are exactly as they are in the film."""
    scenes = []
    for moment in moments:
        visible = [s for s in subtitles if s.start - TICK / 2 <= moment < s.end]
        before = min(LONGEST, max((moment - s.start for s in visible), default=0)) + STEP
        after = min(LONGEST, max((s.end - moment for s in visible), default=0)) + STEP
        shown = round(start + before, 2)
        scenes.append(Scene(moment, start, shown, shown + after, bool(visible)))
        start = shown + after + STEP
    return scenes


def clip_subtitles(source: Path, scenes: list[Scene], folder: Path) -> str:
    """Write the subtitles of the clip and return the name of the file. Apart from the times the lines stay as
    they are, so styles and effects are not touched."""
    lines = read_text(source).split("\n")
    events = []
    for line in lines:
        if line.startswith("Dialogue:"):
            layer, start, end, rest = line.split(",", 3)
            events.append((layer, parse_time(start), parse_time(end), rest))
    style = events[0][3].split(",", 1)[0]
    result = [line for line in lines if not line.startswith("Dialogue:")]
    for scene in scenes:
        for layer, start, end, rest in events:
            times = scene.times(start, end)
            if times:
                result.append(f"{layer},{ass_time(times[0])},{ass_time(times[1])},{rest}")
        add_queue(result, scene, style)
    write_file(folder / "subtitles.ass", "\n".join(result) + "\n")
    return "subtitles.ass"


def add_queue(lines: list[str], scene: Scene, style: str) -> None:
    """Add invisible lines just before the wanted moment.

    VLC reads subtitles and pictures in parallel, and pictures can overtake subtitles. It stops reading the
    file, however, while ten subtitles are waiting. So when it gets to the wanted picture, it has dealt with
    everything before these lines. Each has a time of its own, because of subtitles that begin together VLC
    would draw every one, and half-transparent fields would become darker."""
    for k in range(QUEUE, 0, -1):
        times = f"{ass_time(scene.shown - k * TICK)},{ass_time(scene.end)}"
        lines.append(f"Dialogue: 0,{times},{style},,0,0,0,,{{\\pos(0,0)\\alpha&HFF&}}.")


def clip_pictures(scenes: list[Scene], warm_up: int) -> list[tuple[float, str]]:
    """(time in the clip, file) of every picture. The pictures of a scene are in "0.ppm", "1.ppm"…"""
    timed = [(k * QUICK_STEP, "0.ppm") for k in range(warm_up)]
    for number, scene in enumerate(scenes):
        steps = [scene.start + k * STEP for k in range(int((scene.end - scene.start) / STEP) + 1)]
        times = [time for time in steps if abs(time - scene.shown) > TICK] + [scene.shown]
        timed += [(time, f"{number}.ppm") for time in sorted(times)]
    return timed + [(scenes[-1].end + STEP + k * QUICK_STEP, "0.ppm") for k in range(TRAILING)]


def make_clip(video: str, pictures: list["object"], timed: list[tuple[float, str]], subtitles: str,
              fonts: list[str], folder: Path) -> None:
    """A short film from the pictures, with the subtitles as a track, and the fonts attached to the film."""
    height, width = pictures[0].shape[:2]
    for number, picture in enumerate(pictures):
        (folder / f"{number}.ppm").write_bytes(f"P6 {width} {height} 255\n".encode() + picture.tobytes())
    script = ["ffconcat version 1.0"]
    for (time, name), (following, _) in zip(timed, [*timed[1:], (timed[-1][0] + QUICK_STEP, "")]):
        script += [f"file {name}", f"option framerate {round(1 / TICK)}", f"duration {following - time:.6f}"]
    write_file(folder / "pictures.txt", "\n".join(script) + "\n")
    attached = [argument for font in fonts for argument in ("-attach", str(Path(font).resolve()))]
    size = len(timed) * width * height * BYTES_PER_PIXEL
    wait = map(str, waiting(contents_of(folder / subtitles).longest, size, timed[-1][0]))
    in_folder(folder, [tool("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0",
                       "-i", "pictures.txt", "-i", subtitles, "-i", str(Path(video).resolve()), *attached,
                       "-map", "0:v", "-map", "1:s", "-map", "2:t?", "-c", "copy", "-c:v", "ffv1",
                       "-pix_fmt", "yuv420p", "-fps_mode", "passthrough", "-disposition:s:0", "default",
                       "-metadata:s:t", "mimetype=application/x-truetype-font", *wait, CLIP])
    problems = misplaced(folder / CLIP)
    if problems:                    # the player would leave texts out that it shows in the film
        fail("The clip for the preview came out wrong:\n  " + "\n  ".join(problems))


# ---------------------------------------------------------------- the player

def in_folder(folder: Path, command: list[str], seconds: float = 300) -> str:
    """Run a program inside the work folder, where names need no escaping, and return its messages."""
    try:
        done = subprocess.run(command, cwd=folder, timeout=seconds, stdin=subprocess.DEVNULL,
                              capture_output=True)
    except subprocess.TimeoutExpired:
        fail(f"{Path(command[0]).name} did not finish within {seconds:.0f} seconds")
    messages = (done.stdout + done.stderr).decode("utf-8", "replace")
    if done.returncode:
        fail(f"{Path(command[0]).name} failed ({done.returncode}):\n{messages.strip()[-1500:]}")
    return messages


def draw(player: str, folder: Path) -> str:
    """While VLC writes to a file it does not see attached fonts, so it gets them in a folder."""
    fonts = folder / "fonts"
    fonts.mkdir(exist_ok=True)
    unpack = [argument for i in range(len(streams(folder / CLIP, "attachment")))
              for argument in (f"-dump_attachment:t:{i}", f"fonts/{i}.ttf")]
    if unpack:
        in_folder(folder, [tool("ffmpeg"), "-v", "error", "-nostdin", "-y", *unpack, "-i", CLIP,
                           "-map", "0:v", "-frames:v", "1", "-f", "null", "-"])
    output = ("#transcode{vcodec=mp4v,venc=avcodec{keyint=1,qscale=2},acodec=none,soverlay}"
              f":std{{access=file,mux=ts,dst={DRAWN}}}")
    quiet = ["--dummy-quiet"] if SYSTEM == "Windows" else []
    return in_folder(folder, [player, "-I", "dummy", *quiet, "--ignore-config", "--no-media-library",
                              "--no-video-title-show", "--no-sub-autodetect-file", "--sub-track=0",
                              f"--ssa-fontsdir={fonts}", CLIP, "--sout", output, "vlc://quit"])


def find_player() -> str:
    return vlc() or fail("VLC draws the subtitles, and it was not found.\n"
                         "scripts/check_setup.py shows how to install it. If it is in an unusual place,\n"
                         "name it in the variable VLC.")


def differs(picture: "object", original: "object") -> bool:
    """Whether something has been drawn on the picture. Small differences come from compression."""
    import numpy as np
    difference = np.abs(picture.astype(np.int16) - original.astype(np.int16)).max(axis=2)
    return int((difference > 60).sum()) > 20


def draw_subtitles(video: str, subtitles: Path, moments: list[float], pictures: list["object"],
                   player: str, fonts: list[str], folder: Path) -> tuple[list["object"], str]:
    """(pictures with subtitles, messages of the player). If a picture stays as it was although a subtitle
    belongs there, the player may not have been ready in time, so it gets a clip with a longer beginning."""
    all_subtitles = read_subtitles(subtitles)
    for warm_up in WARM_UPS:
        scenes = plan_scenes(moments, all_subtitles, warm_up * QUICK_STEP + STEP)
        timed = clip_pictures(scenes, warm_up)
        make_clip(video, pictures, timed, clip_subtitles(subtitles, scenes, folder), fonts, folder)
        (folder / DRAWN).unlink(missing_ok=True)
        messages = draw(player, folder)
        places = {timed.index((scene.shown, f"{k}.ppm")): k for k, scene in enumerate(scenes)}
        clip = frames(folder / DRAWN) if (folder / DRAWN).exists() else ()
        drawn = {places[i]: picture for i, (_, picture) in enumerate(clip) if i in places}
        if len(drawn) < len(scenes):
            fail(f"VLC did not finish its work. Its last messages:\n{messages.strip()[-1500:]}")
        unchanged = [clock(scene.moment, 2) for k, scene in enumerate(scenes)
                     if scene.has_text and not differs(drawn[k], pictures[k])]
        if not unchanged:
            break
    else:
        print(f"No subtitle appears at {', '.join(unchanged)}, although there is one. Either it is\n"
              f"transparent at this moment, for example at the start of a fade, or VLC cannot draw it.")
    return [drawn[k] for k in range(len(scenes))], messages


def report_fonts(messages: str) -> None:
    """Say which fonts the player used and which characters no font has. VLC passes on what its
    library for ASS files (libass) tells about them."""
    used = defaultdict(list)
    choice = r"fontselect: \((.+?), -?\d+, -?\d+\) -> .*, ([^,\s]+)\s*$"
    for family, font in re.findall(choice, messages, re.M):
        if font not in used[family]:
            used[family].append(font)
    if used:
        print("Fonts used: " + "; ".join(f"{family} → {', '.join(fonts)}" for family, fonts in used.items()))
    lost = dict.fromkeys(re.findall(r"failed to find any fallback with glyph 0x([0-9A-Fa-f]+)", messages))
    if lost:
        print(f"No font has these characters, so they show as empty boxes: "
              f"{' '.join(chr(int(code, 16)) for code in lost)}\n"
              "Choose a font for this script, or attach one to the film (try it with --font).")


# ---------------------------------------------------------------- the sheet

def label_font(size: int) -> "object":
    """The font that comes with Pillow, so labels look the same on every computer."""
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size)
    except TypeError:                           # Pillow before 10.1 has only one small size
        return ImageFont.load_default()


def draw_sheet(labels: list[str], pictures: list["object"], columns: int) -> "object":
    """One image from all pictures, row by row, each with its label above it."""
    from PIL import Image, ImageDraw
    width, height = pictures[0].size
    font_size = min(40, max(12, width // 28))
    strip, font = font_size * 3 // 2, label_font(font_size)
    columns = min(columns, len(pictures))
    rows = -(-len(pictures) // columns)
    cell_width, cell_height = width + MARGIN, height + strip + MARGIN
    sheet = Image.new("RGB", (columns * cell_width + MARGIN, rows * cell_height), BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    for i, (label, picture) in enumerate(zip(labels, pictures)):
        x, y = MARGIN + i % columns * cell_width, i // columns * cell_height
        draw.text((x + 2, y + strip // 2), label, fill=LABEL_COLOUR, font=font, anchor="lm")
        sheet.paste(picture, (x, y + strip))
    return sheet


def save_sheet(sheet: "object", path: Path) -> None:
    from PIL import Image
    data = io.BytesIO()
    sheet.save(data, Image.registered_extensions()[path.suffix.lower()], quality=92)
    write_file(path, data.getvalue())


# ---------------------------------------------------------------- the program

def parse_arguments() -> argparse.Namespace:
    as_written = argparse.RawDescriptionHelpFormatter
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=as_written)
    parser.add_argument("video", help="the film")
    parser.add_argument("subtitles", help="a subtitle file (ASS, SRT, VTT) or a track of the film: 0:s:0")
    parser.add_argument("times", nargs="*", metavar="TIME", help="moments: 83.5, 1:23.5 or 0:01:23.5")
    parser.add_argument("-o", "--output", required=True, type=Path, help="the sheet, .png or .jpg")
    parser.add_argument("--font", action="append", default=[], metavar="FILE",
                        help="also give the player this font file, as if it were attached to the film")
    parser.add_argument("--zoom", metavar="X:Y:W:H",
                        help="only this part of the picture, in pixels of the film or in percent")
    parser.add_argument("--columns", type=int, default=3, help="pictures in a row (default 3)")
    parser.add_argument("--width", type=int, default=640, help="width of one picture in pixels (default 640)")
    parser.add_argument("--overwrite", action="store_true", help="replace the sheet if it exists already")
    args = parser.parse_args()
    if args.output.suffix.lower() not in (".png", ".jpg", ".jpeg"):
        parser.error("the name of the sheet must end with .png or .jpg")
    if args.columns < 1 or args.width < 16:
        parser.error("--columns starts from 1, --width from 16")
    return args


def zoomed_part(zoom: str, video: str, size: tuple[int, int]) -> tuple[slice, slice]:
    """Rows and columns of the drawn picture that belong to a region of the film."""
    film = video_info(video)
    x, y, w, h = parse_region(zoom, film.width, film.height)
    across, down = size[0] / film.width, size[1] / film.height
    return slice(round(y * down), round((y + h) * down)), slice(round(x * across), round((x + w) * across))


def main() -> int:
    args = parse_arguments()
    rerun_with("PIL", how_to_install="Install it with: python3 -m pip install numpy pillow")
    from PIL import Image
    if args.output.exists() and not args.overwrite:
        fail(f"{args.output} exists already; choose another name or add --overwrite")
    for font in args.font:
        if not Path(font).is_file():
            fail(f"No such file: {font}")
    player = find_player()
    size = displayed_size(args.video, max(LONG_SIDE, args.width))
    part = zoomed_part(args.zoom, args.video, size) if args.zoom else (slice(None), slice(None))
    cells, messages = [], ""
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        subtitles = as_ass(args.video, args.subtitles, folder)
        everything = read_subtitles(subtitles) or fail(f"There are no subtitles in {args.subtitles}")
        moments = sorted({parse_time(text) for text in args.times})
        moments = moments or telling_moments(everything, CHOSEN_MOMENTS)
        progress = Progress("pictures", len(moments))
        for first in range(0, len(moments), AT_ONCE):
            progress.update(first)
            group = moments[first:first + AT_ONCE]
            pictures = pictures_at(args.video, group, size)
            drawn, said = draw_subtitles(args.video, subtitles, group, pictures, player, args.font, folder)
            for picture in (Image.fromarray(picture[part]) for picture in drawn):
                height = max(1, round(args.width * picture.height / picture.width))
                cells.append(picture.resize((args.width, height), Image.LANCZOS))
            messages += said
    save_sheet(draw_sheet([clock(moment, 2) for moment in moments], cells, args.columns), args.output)
    print(f"{args.output}: {len(cells)} picture{'s' * (len(cells) > 1)}, subtitles drawn by VLC")
    report_fonts(messages)
    return 0


if __name__ == "__main__":
    setup_console()
    raise SystemExit(main())
