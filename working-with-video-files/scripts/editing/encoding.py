"""encoding.py -- encoded parts of the picture: joins that match the copied parts, or the whole picture.

  encode_part(part, film, look, encode_all, file, progress, done)
  encoder(look, fps, encode_all)      the arguments of ffmpeg that choose and set the encoder

A join must not be noticed: neither by a decoder, so it gets the size, colours, level and number of waiting
pictures of the source, nor by the eye, so it gets a quality far above what one can see.
"""
from __future__ import annotations

import functools
from fractions import Fraction
from pathlib import Path

import numpy as np

from common.media import has_encoder, run
from common.results import run_ffmpeg
from common.system import Progress, fail

from .film import Film, Source
from .look import Look, interlaced, look_of, place_in_frame
from .packets import frames_in
from .parts import Part, Stretch

# Quality (CRF, lower is better) and speed of the encoder. Joins are short, so they can afford more than the
# eye can see; when the whole picture is encoded, time and the size of the file matter too.
JOIN_QUALITY, JOIN_PRESET = 14, "slow"
FULL_QUALITY, FULL_PRESET = 18, "medium"
KEYFRAME_EVERY = 5              # seconds; a jump in the player lands on a keyframe
X264_PROFILES = {"Constrained Baseline": "baseline", "Baseline": "baseline", "Main": "main", "High": "high",
                 "High 10": "high10", "High 4:2:2": "high422", "High 4:4:4 Predictive": "high444"}
# The same way of storing colours has different names in ffprobe and in the filter "scale"
MATRICES = {"bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601", "bt2020nc": "bt2020"}


# ---------------------------------------------------------------- the encoder

def _joined(settings: dict) -> str:
    return ":".join(f"{name}={value}" for name, value in settings.items())


@functools.lru_cache(maxsize=None)
def encoder(look: Look, fps: Fraction, encode_all: bool) -> tuple:
    """Arguments of ffmpeg for the encoder. A look without a level leaves the choice to the encoder."""
    program = {"h264": "libx264", "hevc": "libx265"}[look.codec]
    if not has_encoder(program):
        fail(f"This build of ffmpeg has no encoder {program}, which is needed for the joins.\n"
             f"Install a complete build (scripts/check_setup.py shows how), or cut only at keyframes.")
    quality, preset = (FULL_QUALITY, FULL_PRESET) if encode_all else (JOIN_QUALITY, JOIN_PRESET)
    arguments = ["-c:v", program, "-preset", preset, "-crf", quality]
    if look.chroma:
        arguments += ["-chroma_sample_location", look.chroma]
    settings = {"repeat-headers": 1,                    # every keyframe carries the settings of the decoder
                "open-gop": 0,                          # no picture refers to one before the last keyframe
                "keyint": round(KEYFRAME_EVERY * fps),
                "bframes": 3 if look.reordering else 0,
                "aq-mode": 3}                           # more bits for dark places, where bands show easily
    if look.codec == "hevc":
        settings |= {"b-pyramid": int(look.reordering > 1), "info": 0, "log-level": "error"}
        if look.level:
            settings["level-idc"] = round(look.level / 3)       # HEVC writes level 5.1 as 153, x265 as 51
        return (*arguments, "-x265-params", _joined(settings))
    settings["b-pyramid"] = "normal" if look.reordering > 1 else "none"
    if not encode_all:
        settings["sps-id"] = 15         # sources use low numbers, so the settings do not replace each other
    if look.profile in X264_PROFILES:
        arguments += ["-profile:v", X264_PROFILES[look.profile]]
    if look.level:
        arguments += ["-level", f"{look.level // 10}.{look.level % 10}"]
        settings["ref"] = 3                             # fits into the memory that any level allows
    return (*arguments, "-x264-params", _joined(settings))


# ---------------------------------------------------------------- black

def _darkest(source: Source, time: float) -> int:
    """Brightness of the darkest places of the frame that appears at `time`. The 1st percentile, so that a few
    stray pixels do not count."""
    begin = source.seek_point(time)
    this_frame = f"trim=start={max(0.0, time - begin - 0.5 / float(source.fps)):.6f}"
    picture = run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{begin:.6f}", "-i", source.path, "-map",
                   f"0:{source.video.index}", "-frames:v", "1", "-vf", f"{this_frame},extractplanes=y",
                   "-f", "rawvideo", "-"]).stdout
    values = np.frombuffer(picture, np.uint8 if look_of(source).bits == 8 else np.dtype("<u2"))
    return int(np.percentile(values, 1)) if len(values) else 1 << 16


def _black_level(stretch: Stretch, look: Look) -> int:
    """Brightness of inserted black. By convention black is 16, but many films go below it, down to 0, and
    next to them a standard black picture would visibly glow in a dark room."""
    levels = [0 if look.full_range else 16 << look.bits - 8]
    for source, time in stretch.beside:
        own = look_of(source)
        if (own.bits, own.full_range) == (look.bits, look.full_range):          # the same scale of brightness
            levels.append(_darkest(source, time))
    return min(levels)


def _black_filter(stretch: Stretch, film: Film, look: Look) -> str:
    grey = 128 << look.bits - 8                         # "no colour"
    return (f"color=c=black:s={look.width}x{look.height}:r={film.fps},format={look.pix_fmt},"
            f"lutyuv=y={_black_level(stretch, look)}:u={grey}:v={grey},"
            f"trim=end_frame={stretch.count},{_numbered(film)}")


# ---------------------------------------------------------------- frames of a source

def _numbered(film: Film, first: int = 0) -> str:
    """Frames get their times from their numbers. ffmpeg cuts off fractions, so without rounding a frame would
    fall on the time of the one before it at rates such as 24000/1001, and disappear."""
    return f"setpts=round((N+{first})/({film.fps})/TB)"


def _source_filter(stretch: Stretch, begin: float, film: Film, look: Look, encode_all: bool) -> str:
    """Exactly the wanted frames on an even grid that starts at 0; reading of the source began at `begin`."""
    piece, frame = stretch.run, 1 / float(film.fps)
    first = piece.start + stretch.offset * frame
    steps = ["bwdif=mode=send_frame"] if interlaced(piece.source) else []
    steps += [f"setpts=round(PTS-{first - begin:.6f}/TB)",
              f"fps=fps={film.fps}:start_time=0:round=near",        # a missing frame repeats the last one
              "tpad=stop=-1:stop_mode=clone",
              f"trim=end_frame={stretch.count}"]
    if encode_all:
        x, y, width, height = place_in_frame(piece.source, look)
        matrix = f":out_color_matrix={MATRICES[look.space]}" if look.space in MATRICES else ""
        brightness = f":out_range={'pc' if look.full_range else 'tv'}"
        steps += [f"scale={width}:{height}:flags=lanczos{brightness}{matrix}",
                  f"pad={look.width}:{look.height}:{x}:{y}:color=black"]
    if piece.picture_fade_in or piece.picture_fade_out:
        steps.append(_numbered(film, stretch.offset))       # fades count from the beginning of the run
    if piece.picture_fade_in:
        steps.append(f"fade=t=in:st=0:d={piece.picture_fade_in * frame:.6f}")
    if piece.picture_fade_out:
        start = (piece.count - piece.picture_fade_out) * frame
        steps.append(f"fade=t=out:st={start:.6f}:d={piece.picture_fade_out * frame:.6f}")
    return ",".join([*steps, _numbered(film)])


def _marks(look: Look) -> str:
    """Properties that travel with every frame. They must be equal in all that is joined, and the encoder
    writes them into the result."""
    known = [("range", look.range), ("colorspace", look.space), ("color_trc", look.transfer),
             ("color_primaries", look.primaries)]
    named = ":".join(f"{name}={value}" for name, value in known if value)
    shape = look.pixel_shape.replace(":", "/")
    return f"format={look.pix_fmt},setsar={shape}" + (f",setparams={named}" if named else "")


# ---------------------------------------------------------------- a whole part

def encode_part(part: Part, film: Film, look: Look, encode_all: bool, file: Path, progress: Progress,
                done: int) -> None:
    """Write one part: its stretches and black, joined before encoding."""
    inputs, graph, names = [], [], ""
    for number, stretch in enumerate(part.stretches):
        if stretch.run is None:
            chain = _black_filter(stretch, film, look)
        else:
            source, first = stretch.run.source, stretch.run.start + stretch.offset / float(film.fps)
            begin = source.seek_point(first)
            length = first - begin + stretch.count / float(film.fps) + 1
            chain = (f"[{len(inputs)}:{source.video.index}]"
                     + _source_filter(stretch, begin, film, look, encode_all))
            inputs.append(["-ss", f"{begin:.6f}", "-t", f"{length:.6f}", "-i", source.path])
        graph.append(f"{chain},{_marks(look)}[stretch{number}]")
        names += f"[stretch{number}]"
    graph.append(f"{names}concat=n={len(part.stretches)}:v=1:a=0[picture]")
    run_ffmpeg([*sum(inputs, []), "-filter_complex", ";".join(graph), "-map", "[picture]", "-r", film.fps,
                *encoder(look, film.fps, encode_all), "-map_metadata", -1, file], progress, done)
    frames = frames_in(file, film.fps)
    if not np.array_equal(np.sort(frames), np.arange(part.count)):
        fail(f"Encoding from frame {part.position} on gave {len(frames)} frames instead of {part.count}")
