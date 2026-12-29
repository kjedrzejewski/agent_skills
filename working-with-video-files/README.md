# Working with video files

Looks into video files, cuts and joins them, compares releases, and puts sound and subtitles into them. The picture is copied, not re-encoded, and every result is checked against its source.

## What it can do

| You want to | Tool |
|---|---|
| know what is in a file and what may cause trouble | `file_info.py` |
| see labelled pictures from chosen moments | `contact_sheet.py` |
| find cuts, black, silence, repeated shots | `find_boundaries.py` |
| cut a part out, or make one film from many files | `edit_video.py` |
| add, replace or remove tracks, fonts, chapters | `package_video.py` |
| see subtitles exactly as a player shows them | `preview_subtitles.py` |
| check that a player really plays sound and subtitles | `check_playback.py` |
| measure and even out loudness, take out a track | `audio_tools.py` |
| find the offset between two releases | `compare_releases.py` |

## Quick start

With Claude: "Cut the advertisement out of movie.mkv", "Make one film out of these episodes", "The subtitles are two seconds late". Claude follows [SKILL.md](SKILL.md).

By hand, from the folder of the skill:

```
python3 scripts/check_setup.py              what is installed, what is missing
python3 scripts/file_info.py movie.mkv      what the file contains
python3 scripts/self_test.py                a one-minute trial on generated clips
```

## What it needs

`check_setup.py` says what is missing and how to install it on this system (macOS, Linux, Windows).

| | |
|---|---|
| **Programs** | Python 3.10+, ffmpeg 5.1+ with the encoders libx264 and libx265, `numpy`, `pillow` |
| **For previews of subtitles and for checking the playback** | VLC |
| **Memory** | 4 GB, for 4K films 8 GB |
| **Computing power** | 4 processor cores are enough, because the picture is copied and only short joins are encoded. Re-encoding a whole film (`--reencode`) is the exception: in 4K it can take many times the length of the film. A graphics card is not required; hardware decoding is used where it works |
| **Disk** | for cutting and joining twice the size of the result, best on an internal disk |
| **Outside services** | none; everything happens on this computer, without an internet connection |

## What is where

| | |
|---|---|
| [SKILL.md](SKILL.md) | habits, choice of tool, the most common tasks |
| **references/** | **background, one file per subject** |
| [file-inspection.md](references/file-inspection.md) | what to watch out for in a file, contact sheets |
| [cutting-and-joining.md](references/cutting-and-joining.md) | keyframes, exact cuts, lists of pieces, verification |
| [sound.md](references/sound.md) | loudness, tracks, sound out of step |
| [subtitles-in-files.md](references/subtitles-in-files.md) | MKV and MP4, tracks, fonts, previews |
| [comparing-releases.md](references/comparing-releases.md) | offset, different speed, missing parts |
| [large-files.md](references/large-files.md) | speed, memory, disk, interruptions |
| **assets/** | [cut-list.example.json](assets/cut-list.example.json), a list of pieces to copy |
| **scripts/** | the tools; each explains itself with `--help` |
| `common/` | finds [shared](../shared), the code used by all three skills |
| **evals/** | example tasks with a description of a good result |

## Related skills

`subtitles-in-a-new-language` makes subtitles, `voice-over-from-subtitles` records a voice. This skill puts their results into the film.
