---
name: working-with-video-files
description: Inspects, cuts, joins, compares and packages video files without losing quality - finds out what a file contains and what to watch out for, makes labelled contact sheets, finds cuts, black and silence to the frame, removes advertisements or intros, joins episodes or parts into one film, copies the picture instead of re-encoding it, adds or replaces audio and subtitle tracks (MKV, MP4), sets languages, titles, default tracks, chapters and fonts, measures and evens out loudness, finds the offset between two releases and previews subtitles exactly as a player shows them. Use it whenever a task touches a video or audio file - MKV, MP4, HEVC, ffmpeg, trimming, merging, remuxing, sync problems, "the subtitles are late", "make one film out of these episodes", "cut this part out", "why does it not play" - even if the user does not name a tool. Making subtitles is the job of subtitles-in-a-new-language, recording a voice the job of voice-over-from-subtitles.
---

# Working with video files

Tools and habits for changing video files exactly as asked, without quality loss, and with proof that nothing else changed.

Commands below are relative to this skill's folder. Every tool explains itself with `--help`.

## Habits that prevent damage

1. **Look first, then act.** `file_info.py` takes a few seconds and shows what usually goes wrong later: a variable frame rate, a track without a language, sound that starts later than the picture.
2. **Never change the source.** Write next to it, check, and only then replace anything, if the user wants that.
3. **Copy, do not re-encode.** Re-encoding takes hours and always loses something. Adding a track, changing a flag or cutting at any frame does not need it; at most a few seconds around a cut do (in a clip of a few seconds that can be half of it).
4. **Exact to the frame, checked by numbers.** "Looks fine" is not a check. Compare frame counts, checksums at the joins and the offset between sound and picture.
5. **A file open in a player is not replaced.** The player would keep showing the old one, or break off.
6. **Try long operations on two minutes first.**

## What it needs

Python 3.10+, ffmpeg 5.1+ with the encoders libx264 and libx265, `numpy`, `pillow`; for previews of subtitles and for checking the playback VLC. `python3 scripts/check_setup.py` shows what is missing. No graphics card, no outside service, no internet connection. Cutting and joining need free disk space of twice the size of the result.

- **The folder `shared`** holds code that all skills of the collection use. It lies next to this skill, or inside it. If it is missing, take it from https://github.com/kjedrzejewski/agent_skills

## When something is missing

Do not stop, and do not quietly switch to something worse.

1. **Look for another way that is already here**: programs, services that are set up, your own tools and connectors.
2. **Try it on a short, hard sample** and judge whether it is good enough for this language and this job.
3. **Offer the user the options**, best first: installing what is missing, another encoder or player that is already there, cutting at the nearest keyframes instead of the exact frame. For each say the quality to expect, the cost, what leaves the computer and what the user has to do.
4. **Wait for consent** before using a paid or outside service, installing or downloading anything, or delivering lower quality than expected. Meanwhile go on with everything that does not depend on it.

A table for every dependency, and an example of how to ask: `../shared/when-something-is-missing.md`. The final report says what was used instead, and what difference it makes.

## What do you want to do?

| Task | Tool | Details |
|---|---|---|
| find out what is in the file, why it does not play | `file_info.py` | `references/file-inspection.md` |
| see pictures from given moments, enlarge a detail | `contact_sheet.py` | `references/file-inspection.md` |
| find cuts, black, silence, repeated shots | `find_boundaries.py` | `references/cutting-and-joining.md` |
| cut something out, join files, one film from many parts | `edit_video.py` | `references/cutting-and-joining.md` |
| measure or even out loudness, take out a track | `audio_tools.py` | `references/sound.md` |
| add, replace or remove audio and subtitle tracks, fonts, chapters | `package_video.py` | `references/subtitles-in-files.md` |
| see how subtitles really look | `preview_subtitles.py` | `references/subtitles-in-files.md` |
| make sure that a player really plays sound and subtitles | `check_playback.py` | `references/subtitles-in-files.md` |
| subtitles from another release do not fit, two versions differ | `compare_releases.py` | `references/comparing-releases.md` |
| very large files, little memory, slow work | | `references/large-files.md` |

## The most common tasks

**What is this file?**

```
python3 scripts/check_setup.py                      # what is installed, what is missing
python3 scripts/file_info.py movie.mkv
```

**Cut out a part** (everything except 2:00–2:30):

```
python3 scripts/find_boundaries.py cuts movie.mkv 1:55-2:35              # where exactly the shots change
python3 scripts/edit_video.py cut movie.mkv --keep 0-2:00.44 --keep 2:29.8-end -o movie.cut.mkv
```

**Join files**, a chapter for each:

```
python3 scripts/edit_video.py concat part1.mp4 part2.mp4 -o whole.mkv
```

**Join episodes into one film**, without repeated openings, credits and recaps, or with subtitles from separate files: that needs a list of pieces. Let the tool write one and edit it, or start from `assets/cut-list.example.json`:

```
python3 scripts/edit_video.py concat part1.mkv part2.mkv --save-list film.json
python3 scripts/edit_video.py film.json plan                    # where each piece lands, how much is copied
python3 scripts/edit_video.py film.json -o film.mkv             # all steps, resumable, with verification at the end
```

The result of cutting and joining is always MKV; `references/cutting-and-joining.md` says why, and how to get an MP4.

**Add a voice track and subtitles**:

```
python3 scripts/package_video.py movie.mkv -o movie.new.mkv \
        --audio "file=voice.m4a; lang=de; title=Voice-over; default" \
        --subtitles "file=movie.de.ass; lang=de; title=Deutsch; default"
```

**Subtitles from another release**:

```
python3 scripts/compare_releases.py my_version.mkv their_version.mkv      # offset, missing parts, different speed
```

## Before you hand over

- Run the check the tool offers (`edit_video.py … verify`; `package_video.py` checks by itself) and read its result.
- Look at pictures from both sides of every join, and listen across it.
- Let a player play it: `check_playback.py` says whether sound and subtitles really come. A track can be complete and still come too late for a player (`references/subtitles-in-files.md`).
- Open the file in a player: does the right audio and subtitle track come on by default, does seeking work?
- If you cannot listen or watch, take what can be measured: the sound offset from `verify`, default tracks and tracks that a player would miss from `file_info.py --thorough`, pictures from `contact_sheet.py` and `preview_subtitles.py`. Say that nobody has watched the result yet.
- A track without a language stays without one: do not guess it. Mention it, or set it when the user knows.
- Tell the user what was re-encoded, if anything, and what could not be done without it.

## More

`README.md` has a map of this skill and a quick start for people.
