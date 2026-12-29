"""checking.py -- the finished file compared with its sources.

  check(film, parts, encoded_all, result, subtitles, work)     list of problems; empty = everything is right

  frames      every frame is in its place, and the data of copied ones are the same as in the source
  joins       pictures around every join, decoded by the processor and by graphics hardware (check_pictures)
  sound       its position against the picture, by comparing it with the sources
  places      whether a player finds sound and subtitles in time (common/interleaving.py)
  the rest    subtitles, chapters, languages and switches of tracks
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from common.interleaving import contents_of, misplaced
from common.media import clock, probe, streams
from common.subtitles import plain_text, read_subtitles
from common.tracks import as_file

from .check_pictures import check_joins, expected_frames
from .film import Film, Source, Track
from .joining import chapters
from .packets import read_packets
from .parts import Part
from .sound import Readers, Segment, TrackReader, segments, sound_form

FRAME_SHIFT = 0.6               # milliseconds; MKV rounds the times of frames to whole milliseconds
SOUND_SHIFT = 1.0               # milliseconds
SOUND_LIKENESS = 0.9            # correlation of sound with its source; encoding leaves more than 0.95
WINDOW, SHORT_WINDOW = 2.0, 0.4         # seconds of sound compared at a time; the least that is enough
QUIET = 0.001                   # softer sound says nothing about its position
TEXT_SHIFT = 0.011              # seconds; ASS counts hundredths of a second


# ---------------------------------------------------------------- frames

def _check_frames(film: Film, parts: list[Part], result: Source) -> list[str]:
    """Number, order and rhythm of all frames, and the data of copied ones."""
    problems, expected = [], expected_frames(parts)
    packets = read_packets(result, 0.0, result.video.duration)
    if len(packets.frame) != len(expected):
        problems.append(f"{len(packets.frame)} frames instead of {len(expected)}")
    first = 0
    for part in parts:
        last = first + (len(part.order) if part.copied else part.count)
        found, data = packets.frame[first:last], packets.data[first:last]
        place = clock(float(part.position / film.fps), 2)
        if not np.array_equal(found if part.copied else np.sort(found), expected[first:last]):
            problems.append(f"frames from {place} on are not the planned ones")
        if part.copied and not np.array_equal(data[1:], part.data[1:]):     # the first one may be marked anew
            problems.append(f"copied pictures from {place} on are not identical with the source")
        first = last
    late = float(packets.off_grid.max(initial=0) / float(result.fps)) * 1000
    if late > FRAME_SHIFT:
        problems.append(f"frames up to {late:.1f} ms away from their places")

    present = len(np.unique(expected))
    copied = sum(len(np.unique(part.order)) for part in parts if part.copied)
    print(f"frames: {len(np.unique(packets.frame))} of {present}, one every {1000 / float(film.fps):.3f} ms "
          f"(at most {late:.2f} ms off); {copied} copied from the sources")
    missing, repeated = film.count - present, len(expected) - present
    if missing or repeated:
        print(f"  kept as in the sources: {missing} missing and {repeated} repeated frames")
    return problems


# ---------------------------------------------------------------- sound

def _shift(original: np.ndarray, found: np.ndarray, rate: int) -> tuple[float, float]:
    """By how many milliseconds `found` is late against `original`, and how much they are alike (0 to 1)."""
    size = 2 ** (len(original) + len(found)).bit_length()
    likeness = np.fft.irfft(np.fft.rfft(found, size) * np.conj(np.fft.rfft(original, size)), size)
    reach = rate // 4                                   # look 250 ms to both sides
    likeness = np.concatenate([likeness[-reach:], likeness[:reach + 1]])
    best = int(np.argmax(likeness))
    strength = float(np.linalg.norm(original) * np.linalg.norm(found)) or 1.0
    return (best - reach) * 1000 / rate, float(likeness[best]) / strength


def _places_to_compare(film: Film, track: Track) -> list[tuple[Segment, int, int]]:
    """(segment, sample inside it, number of samples) at up to three places of every segment, from its
    beginning to its end, where nothing else sounds and no fade changes the volume."""
    form = sound_form(track)
    places: list[tuple[Segment, int, int]] = []
    all_segments = segments(film, track, form)
    for segment in all_segments:
        begin, end = segment.fade_in, segment.count - segment.fade_out
        for other in all_segments:                      # neighbours may reach into this one
            if other.position < segment.position:
                begin = max(begin, other.position + other.count - segment.position)
            elif other is not segment:
                end = min(end, other.position - segment.position)
        window = min(round(WINDOW * form.rate), end - begin)
        if window < SHORT_WINDOW * form.rate:
            continue
        count = min(3, (end - begin) // window)         # without overlaps, because tracks are read forwards
        starts = np.linspace(begin, end - window, count) if count > 1 else [(begin + end - window) // 2]
        places += [(segment, int(start), window) for start in starts]
    return places


def _check_track(film: Film, result: Path, number: int, track: Track) -> list[str]:
    """One sound track: is every tested place where it is in the source?"""
    form, readers = sound_form(track), Readers()
    finished = TrackReader(result, f"0:a:{number - 1}", form)
    problems, measured, quiet = [], [], 0
    for segment, start, window in _places_to_compare(film, track):
        reader = readers.take(segment.path, segment.stream, form, segment.first + start)
        original = reader.read(segment.first + start, window)
        readers.give_back(reader)
        found = finished.read(segment.position + start, window)
        loudest = int(np.argmax(np.abs(original).mean(0)))          # channel
        if np.sqrt((original[:, loudest] ** 2).mean()) < QUIET:
            quiet += 1
            continue
        shift, likeness = _shift(original[:, loudest], found[:, loudest], form.rate)
        measured.append((shift, likeness))
        if abs(shift) > SOUND_SHIFT or likeness < SOUND_LIKENESS:
            place = clock((segment.position + start) / form.rate, 2)
            problems.append(f"sound track {number} at {place}: {shift:+.2f} ms, likeness {likeness:.2f}")
    finished.close()
    readers.close()
    summary = "nothing loud enough to compare"
    if measured:
        shifts, likenesses = zip(*measured)
        summary = (f"{min(shifts):+.2f} to {max(shifts):+.2f} ms against the picture, "
                   f"likeness at least {min(likenesses):.3f}")
    print(f"sound track {number}: {len(measured)} places: {summary}" + (f"; {quiet} silent" if quiet else ""))
    return problems


# ---------------------------------------------------------------- subtitles, chapters, switches

def _check_texts(result: Path, subtitles: list[tuple[Track, Path]], work: Path) -> list[str]:
    """Every subtitle track, taken out of the finished film and compared with the prepared file."""
    problems = []
    for number, (_, file) in enumerate(subtitles):
        taken_out = as_file(result, f"0:s:{number}", work)
        wanted, found = (read_subtitles(path, may_be_empty=True) for path in (file, taken_out))
        taken_out.unlink()
        shifts = [max(abs(a.start - b.start), abs(a.end - b.end)) for a, b in zip(wanted, found)]
        late = max(shifts, default=0)
        same = [plain_text(a.text) for a in wanted] == [plain_text(b.text) for b in found]
        print(f"subtitles {number + 1}: {len(found)} of {len(wanted)}, at most {late * 1000:.0f} ms off")
        if not same or late > TEXT_SHIFT:
            problems.append(f"subtitle track {number + 1} differs from the prepared file")
    return problems


def _check_places(result: Path) -> list[str]:
    """Sound and subtitles have to lie in the file next to their picture."""
    late = max(contents_of(result).behind.values(), default=0.0)
    print(f"places in the file: other tracks at most {late:.2f} s behind the picture")
    return misplaced(result)


def _check_structure(film: Film, result: Path, subtitles: list[tuple[Track, Path]]) -> list[str]:
    """Chapters, and which tracks are switched on."""
    problems, wanted = [], chapters(film)
    found = [(float(chapter["start_time"]), chapter.get("tags", {}).get("title", ""))
             for chapter in probe(result).get("chapters", [])]
    if wanted or found:
        print(f"chapters: {len(found)} of {len(wanted)}")
    in_place = all(abs(a - b) < 0.002 and title == other for (a, title), (b, other) in zip(wanted, found))
    if len(found) != len(wanted) or not in_place:
        problems.append("chapters are not the planned ones")
    for kind, tracks in (("audio", film.audio), ("subtitle", [track for track, _ in subtitles])):
        switched_on = [bool(stream["disposition"]["default"]) for stream in streams(result, kind)]
        if switched_on != [track.default for track in tracks]:
            problems.append(f"{kind} tracks: number or default track are not the planned ones")
    return problems


def check(film: Film, parts: list[Part], encoded_all: bool, result: Path, subtitles: list[tuple[Track, Path]],
          work: Path) -> list[str]:
    """All checks. Prints one line for each and returns the problems."""
    finished = Source("result", result)
    problems = _check_frames(film, parts, finished)
    problems += check_joins(film, parts, encoded_all, finished)
    for number, track in enumerate(film.audio, 1):
        problems += _check_track(film, result, number, track)
    problems += _check_places(result)
    problems += _check_texts(result, subtitles, work)
    problems += _check_structure(film, result, subtitles)
    return problems
