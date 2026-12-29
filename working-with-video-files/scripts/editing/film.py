"""film.py -- what a result consists of: sources, pieces, tracks and labels.

  Source    a film that pieces are taken from; converts between moments and numbers of frames
  Piece     a stretch of a source, with its place in the result
  Track     a sound or subtitle track of the result and where it comes from in every source
  Label     text shown for a while in a corner
  Film      all of this together

Moments are seconds. Those of a source count from its beginning, as a player shows them; those of the result
follow from numbers of frames, because only they add up without rounding.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from fractions import Fraction
from functools import cached_property
from pathlib import Path

from common.media import probe, streams, video_info
from common.system import fail

from .packets import frame_count

USUAL_RATES = [Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001), Fraction(30),
               Fraction(48), Fraction(50), Fraction(60000, 1001), Fraction(60), Fraction(100),
               Fraction(120000, 1001), Fraction(120)]
WITHOUT_INDEX = {"mpegts", "mpeg"}          # recordings of a broadcast, files of a DVD
LONGEST_GROUP = 12.0                        # seconds from keyframe to keyframe, more than broadcasts ever use


def exact_rate(fps: Fraction) -> Fraction:
    """Some files say 23.976 instead of 24000/1001, and in a long film the difference adds up."""
    nearest = min(USUAL_RATES, key=lambda rate: abs(rate - fps))
    return nearest if abs(nearest - fps) < fps / 10000 else fps


class Source:
    """A film that pieces are taken from."""

    def __init__(self, name: str, path: Path):
        self.name, self.path = name, path
        self.video = video_info(path)
        if not self.video.duration:
            fail(f"{path.name} does not state its length, like an interrupted recording.\n"
                 f"Make a complete copy: ffmpeg -i \"{path.name}\" -c copy \"{path.stem} complete.mkv\"")
        self.stream = streams(path, "video")[0]             # everything ffprobe says about the picture
        self.zero = float(probe(path)["format"].get("start_time") or 0)     # the time stamp shown as 0:00
        self.first_frame = self.video.start - self.zero     # when the picture begins, usually 0
        self.fps = exact_rate(self.video.fps)

    def frame(self, time: float) -> int:
        """Number of the frame nearest to a moment; the first one is 0."""
        return round((time - self.first_frame) * float(self.fps))

    def time(self, frame: int) -> float:
        """The moment a frame appears."""
        return self.first_frame + float(frame / self.fps)

    def seek_point(self, time: float) -> float:
        """Where to start reading to get the frame that appears at `time`: half a frame earlier. In a format
        without an index a seek ends somewhere behind the wanted place, among frames that refer to earlier
        ones, so there reading starts a whole group of frames earlier."""
        without_index = probe(self.path)["format"]["format_name"] in WITHOUT_INDEX
        return max(0.0, time - (LONGEST_GROUP if without_index else 0.5 / float(self.fps)))

    @cached_property
    def end(self) -> float:
        """The moment the last frame disappears."""
        return self.time(frame_count(self))


@dataclass
class Piece:
    """A stretch of a source. Times are moments of the source, `position` and `count` frames of the result."""
    number: int
    source: Source
    start: float                        # when its first frame appears
    count: int                          # length in frames
    fps: Fraction                       # frame rate of the result
    position: int = 0                   # its first frame in the result
    black: int = 0                      # black frames before it
    sound_start: float = 0.0            # the sound may begin before the picture and end after it
    sound_end: float = 0.0
    fade_in: float | None = None        # of the sound, seconds; None = only what prevents a click
    fade_out: float | None = None
    picture_fade_in: int = 0            # frames, from black
    picture_fade_out: int = 0           # frames, to black
    chapter: str = ""
    note: str = ""

    @property
    def end(self) -> float:
        return self.start + float(self.count / self.fps)

    def in_result(self, time: float) -> float:
        """A moment of the source as a moment of the result."""
        return float(self.position / self.fps) + time - self.start

    def continues(self, earlier: Piece) -> bool:
        """Whether nothing at all changes between two pieces, so that no join is needed there."""
        same_place = self.source is earlier.source and abs(self.start - earlier.end) < 1e-4
        plain_picture = not (self.black or self.picture_fade_in or earlier.picture_fade_out)
        plain_sound = (self.fade_in is None and earlier.fade_out is None
                       and self.sound_start == self.start and earlier.sound_end == earlier.end)
        return same_place and plain_picture and plain_sound


@dataclass
class Track:
    """A sound or subtitle track of the result. `inputs`: name of a source -> (file, stream like "0:a:1")."""
    title: str
    language: str
    default: bool
    inputs: dict[str, tuple[Path, str]] = field(default_factory=dict)
    marks: tuple[str, ...] = ()         # "forced", "hearing_impaired"…, see marks_of in common/tracks.py


@dataclass
class Label:
    """Text shown for a while in a corner, such as the title of a part. Times are moments of the result."""
    start: float
    end: float
    text: dict[str, list[str]]          # language of the subtitle track -> lines; "*" = any other language

    def lines(self, language: str) -> list[str]:
        return self.text.get(language) or self.text.get("*") or []


@dataclass
class Film:
    """The whole result."""
    title: str
    sources: dict[str, Source]
    pieces: list[Piece]
    audio: list[Track]
    subtitles: list[Track]
    labels: list[Label]

    @property
    def fps(self) -> Fraction:
        return self.pieces[0].fps

    @property
    def count(self) -> int:
        """Length in frames."""
        return self.pieces[-1].position + self.pieces[-1].count

    @property
    def seconds(self) -> float:
        return float(self.count / self.fps)

    @cached_property
    def runs(self) -> list[Piece]:
        """The pieces, with those that simply continue each other put together."""
        runs: list[Piece] = []
        for number, piece in enumerate(self.pieces):
            if number and piece.continues(self.pieces[number - 1]):
                runs[-1] = replace(runs[-1], count=runs[-1].count + piece.count, sound_end=piece.sound_end,
                                   fade_out=piece.fade_out, picture_fade_out=piece.picture_fade_out)
            else:
                runs.append(piece)
        return runs
