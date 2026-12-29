# Cutting and joining

Contents: [Why cutting is not simple](#why-cutting-is-not-simple) · [Finding the exact place](#finding-the-exact-place) · [Quick cuts and joins](#quick-cuts-and-joins) · [The list of pieces](#the-list-of-pieces) · [Sound and subtitles](#sound-and-subtitles) · [Verification](#verification) · [Time, memory and disk](#time-memory-and-disk) · [One film from a series](#one-film-from-a-series) · [When it does not work](#when-it-does-not-work)

## Why cutting is not simple

Compressed video stores a complete picture only every few seconds (a **keyframe**); the frames in between describe changes. Copied video can therefore begin only at a keyframe, and keyframes rarely lie where you want to cut.

`edit_video.py` solves it like this:

```mermaid
flowchart LR
    head["up to the first<br/>keyframe:<br/>re-encoded"] --> middle["between<br/>keyframes:<br/>copied"]
    middle --> tail["the last frames,<br/>if they need<br/>later ones:<br/>re-encoded"]
```

From the first keyframe of a piece on, everything is copied bit by bit. Only the frames before it, a few at the end, and any black are encoded again, at very high quality and with the settings of the source. In a long film that is usually less than one percent of the picture, in a clip of a few seconds it can be half of it. The plan says from which keyframe on a piece is copied.

This works with H.264 and HEVC at a steady frame rate. The sound is always encoded again, see below.

## Finding the exact place

```
find_boundaries.py cuts movie.mkv 1:55-2:35        hard cuts and black, exact to the frame
find_boundaries.py silence movie.mkv 1:55-2:35
find_boundaries.py loudness movie.mkv 1:55-2:35    how the sound fades in and out
contact_sheet.py movie.mkv --start 1:59 --end 2:01 --count 24 -o around.png
```

- The time printed for a cut is the time of the **first frame of the new shot**. Use it as the end of one piece and the start of the next.
- **Picture and sound rarely end together.** Music rings on into the black, or a conversation starts under the last picture of the previous scene. Give the sound its own limits (`sound_start`, `sound_end`).
- Look at pictures from both sides of every place before you cut. One frame of an advertisement is visible.

## Quick cuts and joins

```
edit_video.py cut movie.mkv --keep 0:12-10:33 --keep 12:05-end -o short.mkv
edit_video.py cut movie.mkv --drop 21:14-25:02 -o without-the-break.mkv
edit_video.py concat part1.mp4 part2.mp4 -o whole.mkv
```

- `--plan` only shows what would happen. `--save-list film.json` writes the list of pieces instead, as a start for something bigger.
- Joined files become chapters, unless they bring chapters of their own.
- **The result is always MKV.** Joins bring their own settings of the decoder inside the picture, and some players refuse that in MP4. When it has to be MP4, add `--reencode` and put the result into MP4 with `package_video.py`.

## The list of pieces

A JSON file (`assets/cut-list.example.json`); times in seconds or `m:ss`, file names relative to the list:

```json
{
  "sources": {"a": "part1.mkv", "b": "part2.mkv"},
  "pieces": [
    {"source": "a", "start": 12.48, "end": "10:33", "chapter": "Part 1"},
    {"source": "b", "start": 95.2, "end": 1310.0, "black": 1.0, "fade_in": 0.5, "fade_out": 1.0,
     "sound_start": 94.8, "sound_end": 1311.5, "chapter": "Part 2"}
  ]
}
```

| Field | Meaning |
|---|---|
| `start`, `end` | picture; the frame at `end` is no longer included. Left out, they mean the beginning and the end of the file |
| `sound_start`, `sound_end` | sound, if it should start earlier or ring on longer |
| `black` | seconds of black before the piece |
| `fade_in`, `fade_out` | the sound rises or falls over this time, in seconds |
| `picture_fade_in`, `picture_fade_out` | the picture comes from black or goes to black over this time |
| `chapter` | name of the chapter that starts here |
| `note` | a remark for yourself, shown in the plan |

Only `source` is required. Times between two frames are moved to the nearest one, with a message.

Optional sections of the list:

- `audio` and `subtitles` choose the tracks. For every source, `tracks` names a stream (`"0:a:1"` is the second sound track) or a separate file with the same time line. Left out = all tracks the sources have in common, `[]` = none. A source without the track stays silent there, or without subtitles.
- `labels` shows a text in the upper right corner for a while, for example the title of a part. `text` holds the lines for each language of the subtitles; `"*"` stands for all others. The second line is the large one.
- `title` is the title of the film.

```
edit_video.py film.json plan             where every piece lands and how much is copied; writes nothing
edit_video.py film.json -o film.mkv      all steps
```

The steps are `plan`, `picture`, `sound`, `subtitles`, `join` and `verify`, and each can be run alone: `edit_video.py film.json picture -o film.mkv`. Finished parts stay in the folder `film.work`, so after an interruption or a change of the list only what is missing is made. Delete the folder when the film is ready.

## Sound and subtitles

- Sound is cut to the sample, with a transition of a few milliseconds against clicks, and encoded again as a whole. Cutting compressed sound without that would leave gaps at every join. Lossless tracks stay lossless (FLAC), all others become AAC at a high bit rate.
- Every track is cut in the same places: the original, a voice-over, subtitles in all languages.
- Subtitles that run across a cut are shortened, not lost. Styles and attached fonts are kept. Subtitles that are pictures (Blu-ray, DVD) cannot be cut and are left out, with a message.
- Special marks of a track, such as "forced" or "for the hearing impaired", are kept.

## Verification

`verify` compares the result with the sources:

1. the number of frames and equal distances between them,
2. every copied part: same packets as in the source,
3. every join: the frames around it decoded and compared one by one, by the processor and by graphics hardware,
4. sound against picture at sample points through the whole film,
5. sound and subtitles in the file next to their picture, where a player finds them in time,
6. subtitles, chapters and the tracks that are on by default.

The last line says "Check: everything is right" or how many problems there are. The exit code is 0 only when all is right. `edit_video.py film.json verify -o film.mkv` repeats the check.

Then use your eyes and ears: pictures from both sides of each join, sound across it, seeking to a place shortly after it.

## Time, memory and disk

| One hour of film | Time | Memory |
|---|---|---|
| copied, a few cuts, 1080p or 4K | a few minutes, most of it for the sound and the check | 1 GB in 1080p, 3 GB in 4K |
| `--reencode`, 1080p | about 5 hours of work for a single processor core, shared by all cores | 1 GB |
| `--reencode`, 4K | about 20 hours of work for a single core | 3 GB |

- Every place where a piece begins between two keyframes costs seconds in 1080p and up to a minute in 4K.
- Every sound track is encoded and checked separately, so films with many tracks take longer.
- The disk needs twice the size of the result: the parts in the work folder and the finished film. `--work` puts the parts on another disk.

`package_video.py` only copies. It takes seconds and room for one more film. In memory it holds as much of the film as its longest subtitle lasts, usually less than 100 MB.

## One film from a series

What usually belongs into it, and what does not:

| Keep | Leave out |
|---|---|
| the opening once, at the very start | all later openings |
| all story scenes, also those before the opening | recaps, previews, advertisements, episode number cards |
| the credits once, at the very end | licence screens, repeated credits |

- **The end of one episode is often shown again at the start of the next.** `find_boundaries.py repeats part1.mkv part2.mkv` finds such shots; dialogue in the subtitles helps too. Flashbacks to much earlier scenes are part of the story and stay.
- Mark the start of each episode with a chapter and, if wanted, with a label on screen for a few seconds. A label in the subtitles is not burned into the picture and can be switched off.
- Logos that lie on the picture itself cannot be removed without re-encoding and retouching. Say so.
- Check that loudness does not jump between episodes (`audio_tools.py loudness`).

## When it does not work

| Message or symptom | Cause and remedy |
|---|---|
| "The picture cannot be copied as it is", exit code 3 | the lines below it say why: another codec, size, colour or frame rate than the first source, a variable frame rate, an interlaced or rotated picture. `--reencode` encodes the whole picture in the look of the first source: slow, and a little quality is lost. Ask the user first |
| "left out: audio track…" | not every source has such a track; name the tracks in the list |
| "This build of ffmpeg has no encoder…" | install a complete build, see `check_setup.py` |
| picture breaks up right after a join | the player keeps old decoder settings; play it in another player and run `verify` before blaming the file |
| short stutter at a join | a frame missing or doubled: check `start` and `end` against `find_boundaries.py cuts` |
| sound drifts away slowly | the parts have different real lengths of picture and sound; `verify` shows from where |
