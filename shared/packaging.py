"""packaging.py -- puts sound, subtitles, chapters and fonts into a film without touching its picture.

  package(movie, result, sounds, texts, …)     writes the new film, checks it, and only then gives it its name
  described_track("file=voice.m4a; lang=de; default", "audio")     -> Entry, a track to be added
  described_own_track("0:a:0; lang=ja", movie) another language or title for a track the film already has
  own_tracks(movie, "audio")                   tracks the film already has

MKV keeps all tracks as they are, styled subtitles together with their fonts. MP4 knows only plain subtitles,
one at a time: styles are left out, and subtitles shown together are put into one. Sound that MP4 players do
not understand is converted to AAC, and HEVC gets the mark "hvc1" that Apple devices insist on.
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path

from .interleaving import contents_of, misplaced, waiting
from .languages import find_language, language_of_file
from .media import clock, parse_time, probe, run, streams, video_info
from .mp4_switches import switch_off
from .results import check_target, put_in_place, run_ffmpeg, unfinished_name
from .subtitles import Subtitle, flatten, plain_text, read_subtitles, read_text, write_srt
from .system import Progress, fail, write_file
from .tracks import (BITMAP_SUBTITLES, FONT_TYPES, TEXT_FILES, as_file, chapter_text, find_stream, is_unicode,
                     language_code, language_of, marks_of, track_code)

FIELDS = ("file", "track", "lang", "title", "default", "forced", "encoding")
MKV_SUBTITLES = {"ass", "ssa", "subrip"}                # text that MKV keeps as it is; other text becomes SRT
MP4_SOUND = {"aac", "mp3", "ac3", "eac3", "alac"}       # what players of MP4 files understand
AAC_KBIT_PER_CHANNEL = 96                               # for sound that has to be converted
SETTINGS_UNITS = {"h264": 7, "hevc": 33}                # units of a stream that hold settings of the decoder
COVER_TYPES = {"png": "image/png", "mjpeg": "image/jpeg"}
NAMES_OF_PROGRAMS = re.compile(r"handler|media|gpac|l-smash|mainconcept", re.I)      # not names of tracks


@dataclass
class Entry:
    """One sound or subtitle track of the result."""
    kind: str                   # "audio" or "subtitle"
    path: Path
    stream: str                 # for example "0:a:0"
    codec: str
    language: str = ""
    title: str = ""
    default: bool = False
    marks: tuple[str, ...] = ()         # "forced", "comment"…, see marks_of
    encoding: str = ""


@dataclass
class Extras:
    """What else can go into a film."""
    chapters: Path | None = None        # instead of those of the film
    fonts: list[Path] = field(default_factory=list)
    title: str | None = None
    own_fonts: bool = True              # those attached to the film stay


def is_mp4(file: Path) -> bool:
    return file.suffix.lower() == ".mp4"


# ---------------------------------------------------------------- what goes into the result

def described_track(text: str, kind: str) -> Entry:
    """"file=voice.m4a; lang=de; default" -> Entry."""
    parts = [part.strip() for part in text.split(";") if part.strip()]
    if os.path.isfile(os.path.expanduser(text)):        # just the name of a file, perhaps with ";" in it
        parts = [f"file={text}"]
    fields: dict[str, str] = {}
    for number, part in enumerate(parts):
        name, sign, value = part.partition("=")
        name, is_switch = name.strip().lower(), name.strip().lower() in ("default", "forced")
        if number == 0 and name not in FIELDS:
            name, value = "file", part                  # only the name of a file, perhaps with "=" in it
        elif name not in FIELDS or is_switch == bool(sign):
            fail(f"Cannot read \"{part}\" in \"{text}\". Fields: {', '.join(FIELDS)}", 2)
        fields[name] = value.strip()
    path = Path(fields.get("file", "")).expanduser()
    if not path.is_file():
        fail(f"No such file: {path}" if "file" in fields else f"\"{text}\" names no file (file=…)", 2)
    if not path.stat().st_size:
        fail(f"{path.name} is empty", 2)
    stream = fields.get("track", f"0:{kind[0]}:0")
    if not re.fullmatch(r"0:(?:[a-z]:)?\d+", stream):
        fail(f"Cannot read track={stream} (example: track=0:{kind[0]}:1, the second one)", 2)
    code = language_code(fields["lang"]) if fields.get("lang") else ""
    language = find_language(code) if code else language_of_file(path)
    return Entry(kind, path, stream, find_stream(path, stream, kind)["codec_name"],
                 language=language.code if language else code,
                 title=fields.get("title") or (language.native if language else ""),
                 default="default" in fields, marks=("forced",) if "forced" in fields else (),
                 encoding=fields.get("encoding", ""))


def described_own_track(text: str, movie: Path) -> tuple[str, dict[str, str]]:
    """"0:a:0; lang=ja; title=Original" -> ("0:a:0", {"lang": "ja", "title": "Original"})."""
    name, *parts = [part.strip() for part in text.split(";")]
    fields = {key.strip().lower(): value.strip() for key, _, value in (part.partition("=") for part in parts if part)}
    if not re.fullmatch(r"0:[as]:\d+", name) or not fields or not set(fields) <= {"lang", "title"}:
        fail(f"Cannot read \"{text}\" (example: \"0:a:0; lang=ja; title=Original\")", 2)
    find_stream(movie, name, "audio" if name[2] == "a" else "subtitle")         # stops here if there is none
    if "lang" in fields:
        fields["lang"] = language_code(fields["lang"])
    return name, fields


def title_of(tags: dict) -> str:
    """Name of a track. MP4 has no field for it, so it stands where the writing program puts its own name."""
    handler = tags.get("handler_name", "")
    return tags.get("title") or ("" if NAMES_OF_PROGRAMS.search(handler) else handler)


def own_tracks(movie: Path, kind: str, dropped: tuple[str, ...] = ()) -> list[Entry]:
    """Tracks the film already has, without the dropped ones."""
    found = []
    for number, stream in enumerate(streams(movie, kind)):
        name = f"0:{kind[0]}:{number}"
        if name not in dropped:
            found.append(Entry(kind, movie, name, stream.get("codec_name", "?"), language_of(stream),
                               title_of(stream.get("tags", {})), bool(stream["disposition"]["default"]),
                               marks_of(stream)))
    return found


def in_order(own: list[Entry], added: list[Entry]) -> list[Entry]:
    """The default track first, because some players simply take the first one; then the film's own tracks,
    then the added ones. A new default track switches the old one off. Sound always has a default track."""
    marked = [entry for entry in added if entry.default]
    if len(marked) > 1:
        fail(f"Only one {marked[0].kind} track can be the default one, not {len(marked)}", 2)
    tracks = marked + own + [entry for entry in added if not entry.default]
    chosen = next((entry for entry in tracks if entry.default), None)
    if not chosen and tracks and tracks[0].kind == "audio":
        chosen = tracks[0]
    return [replace(entry, default=entry is chosen) for entry in tracks]


# ---------------------------------------------------------------- subtitles in the form the container needs

def in_utf8(entry: Entry, folder: Path) -> Path:
    """A copy of the subtitle file in UTF-8, the only encoding that every player reads correctly."""
    if not entry.encoding and not is_unicode(entry.path):
        fail(f"{entry.path.name} is not in UTF-8. Add its encoding to the description of the track, "
             f"for example encoding=cp1252 (Western Europe), cp1250, cp1251, gb18030 or shift_jis.", 2)
    return write_file(folder / f"utf8_{entry.path.name}", read_text(entry.path, entry.encoding))


def without_empty_lines(subtitles: list[Subtitle]) -> list[Subtitle]:
    """In an SRT file an empty line inside a subtitle would end it, and the rest would be lost."""
    return [replace(subtitle, text=re.sub(r"\n(?:[ \t]*\n)+", "\n", subtitle.text)) for subtitle in subtitles]


def prepare_subtitles(entries: list[Entry], result: Path, folder: Path) -> list[Entry]:
    """Subtitles the container can hold. MKV takes styled and plain text as it is. For MP4 all become plain
    text without overlaps, because there a subtitle ends when the next one begins."""
    prepared = []
    for number, entry in enumerate(entries):
        name = f"subtitles {entry.stream} of {entry.path.name}"
        if entry.path.suffix.lower() in TEXT_FILES:
            entry.path = in_utf8(entry, folder)
        if entry.codec in BITMAP_SUBTITLES:
            if is_mp4(result):
                print(f"left out: {name} are pictures, not text")
                continue
        elif is_mp4(result) or entry.codec not in MKV_SUBTITLES:
            text = without_empty_lines(read_subtitles(as_file(entry.path, entry.stream, folder), may_be_empty=True))
            if not text:
                print(f"left out: {name} have no text, only drawings or nothing at all")
                continue
            entry.path = write_srt(folder / f"plain_{number}.srt", flatten(text) if is_mp4(result) else text)
            entry.stream = "0:s:0"
        prepared.append(entry)
    return prepared


# ---------------------------------------------------------------- chapters

def read_chapters(file: Path, end: float) -> str:
    """Chapters from a file in any of the three formats, in the form ffmpeg reads."""
    text = read_text(file)
    if text.startswith(";FFMETADATA"):
        return text
    names = dict(re.findall(r"^CHAPTER(\d+)NAME=(.*)$", text, re.M))
    marks = [(parse_time(time), names.get(number, "").strip())
             for number, time in re.findall(r"^CHAPTER(\d+)=\s*([\d:.,]+)", text, re.M)]
    for time, title in re.findall(r"^\s*((?:\d+:)?\d+:\d+(?:[.,]\d+)?)\s*[-–—]?\s*(\S.*)$", text, re.M):
        marks.append((parse_time(time), title.strip()))
    if not marks:
        fail(f"No chapters found in {file.name}. Write one per line, for example: 12:30 Title", 2)
    late = [title for time, title in marks if time >= end]
    if late:
        fail(f"{file.name}: chapter \"{late[0]}\" starts after the end of the film ({clock(end, 1)})", 2)
    return chapter_text(sorted(marks), end)


# ---------------------------------------------------------------- arguments of ffmpeg

def sound_arguments(entry: Entry, number: int, result: Path) -> list:
    """Copy the sound when the container can hold it, otherwise convert it to AAC."""
    if is_mp4(result) and entry.codec not in MP4_SOUND:
        print(f"sound {number + 1}: MP4 players do not understand {entry.codec}, converting to AAC")
        channels = int(find_stream(entry.path, entry.stream, "audio")["channels"])
        return [f"-c:a:{number}", "aac", f"-b:a:{number}", f"{AAC_KBIT_PER_CHANNEL * channels}k"]
    arguments = [f"-c:a:{number}", "copy"]
    if not is_mp4(result) and "mp4" in probe(entry.path)["format"]["format_name"]:
        # Encoders begin with a block of silence, which MP4 places before 0:00. In MKV nothing can lie there,
        # so ffmpeg would move all other tracks instead, and the picture would start later.
        arguments += [f"-bsf:a:{number}", "noise=drop='lt(pts,0)'"]
    return arguments


def names_and_switches(entries: list[Entry], result: Path) -> list:
    arguments = []
    for number, entry in enumerate(entries):
        stream = f"{entry.kind[0]}:{number}"
        switches = "+".join((*(["default"] if entry.default else []), *entry.marks)) or "0"
        arguments += [f"-metadata:s:{stream}", f"language={track_code(entry.language, result) or 'und'}",
                      f"-metadata:s:{stream}", f"title={entry.title}", f"-disposition:{stream}", switches]
        if is_mp4(result) and entry.title:              # see title_of
            arguments += [f"-metadata:s:{stream}", f"handler_name={entry.title}"]
    return arguments


def cover_file(movie: Path, folder: Path) -> list[tuple[Path, str]]:
    """The cover of the film as a file, with its type, if there is one. ffmpeg shows it as another picture."""
    for stream in probe(movie)["streams"]:
        if stream.get("disposition", {}).get("attached_pic") and stream["codec_name"] in COVER_TYPES:
            kind = COVER_TYPES[stream["codec_name"]]
            cover = folder / f"cover.{'png' if kind == 'image/png' else 'jpg'}"
            run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", movie, "-map", f"0:{stream['index']}",
                 "-c", "copy", "-frames:v", "1", "-f", "image2", "-update", "1", cover])
            return [(cover, kind)]
    return []


def attached_name(stream: dict) -> str:
    return stream.get("tags", {}).get("filename", "")


def is_font(stream: dict) -> bool:
    """Whether something attached to a film is a font. The type is given in many ways, or not at all."""
    kind = stream.get("tags", {}).get("mimetype", "").lower()
    return "font" in kind or "opentype" in kind or Path(attached_name(stream)).suffix.lower() in FONT_TYPES


def attachments(movie: Path, with_fonts: bool = True) -> list[dict]:
    """What is attached to the film: fonts, and sometimes pictures or texts."""
    return [stream for stream in streams(movie, "attachment") if with_fonts or not is_font(stream)]


def check_fonts(fonts: list[Path], result: Path) -> None:
    """Refuse early what cannot work."""
    if fonts and is_mp4(result):
        fail("MP4 cannot hold fonts, and its subtitles have no styles. Choose .mkv or leave out --font.", 2)
    for font in fonts:
        if font.suffix.lower() not in FONT_TYPES or not font.is_file():
            fail(f"Not a font file: {font} (expected .ttf, .otf or .ttc)", 2)


def mkv_arguments(movie: Path, fonts: list[Path], folder: Path, own_fonts: bool = True, source: int = 0) -> list:
    """What is attached to the film (without its fonts if `own_fonts` is off), new fonts and the cover.
    `source` is the number of the input from which the attachments of the film are taken."""
    kept = attachments(movie, own_fonts)
    own = [attached_name(stream) for stream in kept]
    added = [(font, FONT_TYPES[font.suffix.lower()]) for font in fonts if font.name not in own]
    added += cover_file(movie, folder)
    arguments = ["-default_mode", "passthrough", "-c:t", "copy"]
    for stream in kept:
        arguments += ["-map", f"{source}:{stream['index']}"]
    for number, (file, kind) in enumerate(added, len(own)):
        arguments += ["-attach", file, f"-metadata:s:t:{number}", f"mimetype={kind}",
                      f"-metadata:s:t:{number}", f"filename={file.name}"]
    return arguments


def changes_settings(movie: Path) -> bool:
    """Whether the stream brings new settings of the decoder on the way, as films joined from parts do."""
    video = video_info(movie)
    if video.codec not in SETTINGS_UNITS:
        return False
    only_settings = f"filter_units=pass_types={SETTINGS_UNITS[video.codec]}"
    listing = run(["ffmpeg", "-v", "error", "-nostdin", "-i", movie, "-map", f"0:{video.index}",
                   "-c", "copy", "-bsf:v", only_settings, "-f", "framecrc", "-"]).stdout.decode()
    return len({line.split(",")[5] for line in listing.splitlines() if not line.startswith("#")}) > 1


def mp4_arguments(movie: Path) -> list:
    """What an MP4 file needs besides its tracks. Says what cannot be taken over."""
    if changes_settings(movie):
        print("note: the picture changes the settings of the decoder on the way, as joined films do. Some\n"
              "  players refuse this in MP4; edit_video.py --reencode makes a film with one set of them.")
    if streams(movie, "attachment"):
        print("left out: attached fonts, because subtitles in MP4 have no styles")
    arguments = ["-movflags", "+faststart"]             # the index comes first, so playing starts at once
    if video_info(movie).codec == "hevc":
        arguments += ["-tag:v:0", "hvc1"]
    return arguments


def write_film(movie: Path, sounds: list[Entry], texts: list[Entry], extras: Extras, target: Path,
               folder: Path) -> None:
    """One pass of ffmpeg: the picture copied, tracks in order, names and switches set.

    Subtitles and fonts of the film come from a second opening of the same file, its cover from a file of its
    own. Taken together with the picture they make ffmpeg wait, because they have no packets for minutes, and
    it then writes the added sound behind the whole picture. Such a file looks right, but players find no
    sound. Long subtitles and holes in the sound have a similar effect; see interleaving.py."""
    video, inputs = video_info(movie), [(movie, "picture and sound")]

    def input_number(path: Path, purpose: str) -> int:
        if (path, purpose) not in inputs:
            inputs.append((path, purpose))
        return inputs.index((path, purpose))

    arguments = ["-map", f"0:{video.index}", "-c:v", "copy"]
    for entries, purpose in ((sounds, "picture and sound"), (texts, "subtitles and fonts")):
        for entry in entries:
            arguments += ["-map", f"{input_number(entry.path, purpose)}:{entry.stream[2:]}"]
    for number, entry in enumerate(sounds):
        arguments += sound_arguments(entry, number, target)
    if texts:
        arguments += ["-c:s", "mov_text" if is_mp4(target) else "copy"]
    arguments += names_and_switches(sounds, target) + names_and_switches(texts, target)
    if is_mp4(target):
        arguments += mp4_arguments(movie)
        for cover, _ in cover_file(movie, folder):
            arguments += ["-map", f"{input_number(cover, 'cover')}:0", "-disposition:v:1", "attached_pic"]
    else:
        source = input_number(movie, "subtitles and fonts") if attachments(movie, extras.own_fonts) else 0
        arguments += mkv_arguments(movie, extras.fonts, folder, extras.own_fonts, source)
    chapters_from = 0
    if extras.chapters:
        chapters = write_file(folder / "chapters.txt", read_chapters(extras.chapters, video.duration))
        chapters_from = input_number(chapters, "chapters")
    arguments += ["-map_metadata", 0, "-map_chapters", chapters_from]
    if extras.title is not None:
        arguments += ["-metadata", f"title={extras.title}"]
    longest = max((contents_of(entry.path).longest for entry in texts), default=0.0)
    arguments += waiting(longest + contents_of(movie).pause, movie.stat().st_size, video.duration)
    opened = [argument for file, _ in inputs for argument in ("-i", file)]
    run_ffmpeg([*opened, *arguments, target], Progress("  copying", video.duration * float(video.fps)))
    if is_mp4(target):
        switch_off(target, keep_on=[entry.default for entry in texts])


# ---------------------------------------------------------------- checking

def changed_texts(target: Path, texts: list[Entry], folder: Path) -> list[str]:
    """Subtitles from files, read back from the finished film and compared with what was put in."""
    def words(path: Path) -> list[str]:
        return [plain_text(subtitle.text) for subtitle in read_subtitles(path, may_be_empty=True)]

    return [f"subtitle track {number + 1} does not read the same as the file it comes from"
            for number, entry in enumerate(texts) if entry.path.suffix.lower() in TEXT_FILES
            and words(entry.path) != words(as_file(target, f"0:s:{number}", folder))]


def faults(target: Path, movie: Path, sounds: list[Entry], texts: list[Entry], folder: Path) -> list[str]:
    """What in the written file is not as it should be."""
    found, before, after = [], contents_of(movie), contents_of(target)
    if after.frames != before.frames or abs(after.length - before.length) > 0.002:
        found.append(f"the picture has {after.frames} frames in {after.length:.3f} s instead of "
                     f"{before.frames} in {before.length:.3f} s")
    for kind, group in (("audio", sounds), ("subtitle", texts)):
        tracks = streams(target, kind)
        if len(tracks) != len(group):
            found.append(f"{len(tracks)} {kind} tracks instead of {len(group)}")
        for number, (track, entry) in enumerate(zip(tracks, group), 1):
            language = track.get("tags", {}).get("language", "und")
            wanted = track_code(entry.language, target) or "und"
            if language != wanted:
                found.append(f"{kind} track {number}: language {language} instead of {wanted}")
            if bool(track["disposition"]["default"]) != entry.default:
                found.append(f"{kind} track {number} should start {'on' if entry.default else 'off'}")
    return found + misplaced(target) + changed_texts(target, texts, folder)


def show(result: Path, sounds: list[Entry], texts: list[Entry]) -> None:
    """The tracks of the finished file."""
    video, size = video_info(result), result.stat().st_size / 1e6
    print(f"Written: {result} ({size:.1f} MB, {clock(video.duration, 1)})")
    print(f"  picture: {video.codec} {video.width}x{video.height}, copied")
    for name, kind, group in (("sound", "audio", sounds), ("subtitles", "subtitle", texts)):
        for number, (entry, stream) in enumerate(zip(group, streams(result, kind)), 1):
            notes = [entry.title or "(no title)", f"[{entry.language or '?'}]", stream["codec_name"],
                     "default" if entry.default else "", *entry.marks]
            print(f"  {name} {number}: {' '.join(filter(None, notes))}")
    fonts = [stream["tags"].get("filename", "?") for stream in streams(result, "attachment")]
    attached = f"; attached: {', '.join(fonts)}" if fonts else ""
    print(f"  chapters: {len(probe(result)['chapters'])}{attached}")


# ---------------------------------------------------------------- the whole job

def package(movie: Path, result: Path, sounds: list[Entry], texts: list[Entry], extras: Extras = Extras(),
            dropped: tuple[str, ...] = (), keep_subtitles: bool = True, titles: dict[str, str] | None = None,
            described: list[tuple[str, dict[str, str]]] | None = None, overwrite: bool = False) -> None:
    """Write `result`: the film with its own tracks and the added ones. The new file is written next to the
    target under a hidden name, read back and compared, and only then takes its place.

    dropped    tracks of the film that are left out, for example ("0:a:1",)
    titles     names for sound tracks of the film that have none, for example {"0:a:0": "Original"}
    described  languages and titles for tracks of the film, see described_own_track"""
    if result.suffix.lower() not in (".mkv", ".mp4"):
        fail("The result must be an .mkv or .mp4 file", 2)
    result = result.expanduser().resolve()
    added = {entry.path for entry in sounds + texts}
    check_target(result, [movie, *added], overwrite, sum(file.stat().st_size for file in {movie, *added}))
    own_sounds = own_tracks(movie, "audio", dropped)
    own_texts = own_tracks(movie, "subtitle", dropped) if keep_subtitles else []
    for entry in own_sounds:
        entry.title = entry.title or (titles or {}).get(entry.stream, "")
    for name, fields in described or []:
        for entry in own_sounds + own_texts:
            if entry.stream == name:
                entry.language, entry.title = fields.get("lang", entry.language), fields.get("title", entry.title)
    all_sounds, all_texts = in_order(own_sounds, sounds), in_order(own_texts, texts)
    if not keep_subtitles and extras.own_fonts and (fonts := list(filter(is_font, attachments(movie)))):
        # A player prefers an attached font to an installed one of the same family, so the fonts of the old
        # subtitles would change the look and the width of the new ones.
        extras = replace(extras, own_fonts=False)
        if not is_mp4(result):
            print(f"left out: fonts attached to the film for its subtitles ({', '.join(map(attached_name, fonts))})."
                  f"\n  If the new subtitles need one of them, add it with --font, or keep all of them by leaving"
                  f"\n  out the old subtitles one by one, with --drop 0:s:0, instead of --no-subtitles.")
    for stream in streams(movie, "video")[1:]:
        print(f"left out: picture 0:{stream['index']}, because only the first one is taken")
    unfinished = unfinished_name(result)
    try:
        with tempfile.TemporaryDirectory(prefix="package_video_") as folder:
            all_texts = prepare_subtitles(all_texts, result, Path(folder))
            write_film(movie, all_sounds, all_texts, extras, unfinished, Path(folder))
            found = faults(unfinished, movie, all_sounds, all_texts, Path(folder))
        if found:
            fail("The written file is not right, so it was removed:\n  " + "\n  ".join(found))
        put_in_place(unfinished, result)
    finally:
        unfinished.unlink(missing_ok=True)
    show(result, all_sounds, all_texts)
