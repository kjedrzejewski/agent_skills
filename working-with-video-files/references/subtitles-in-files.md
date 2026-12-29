# Tracks and subtitles inside a file

## MKV or MP4

| | MKV | MP4 |
|---|---|---|
| subtitles | all kinds, styled ASS included | plain text only |
| fonts | can be attached | no |
| plays on | computers, media centres, many televisions | almost everything, web pages and phones included |

Choose MKV for a film with styled subtitles or several languages, MP4 for sharing and for devices. The same picture can be put into either without re-encoding.

## Which player shows what

| Player | Styled ASS in MKV |
|---|---|
| VLC, mpv, IINA | complete: positions, colours, attached fonts |
| Jellyfin in a browser | complete; other Jellyfin clients convert or burn the subtitles in |
| Infuse | yes, attached fonts in current versions |
| Plex | often burned into the picture while playing, which strains the server |
| built-in players of televisions | expect plain text; some show no ASS at all, SRT works |
| web browsers | only WebVTT |

So include an SRT track, or put an SRT file next to the film, whenever the player is not known.

## Adding tracks

```
package_video.py movie.mkv -o movie.new.mkv \
    --audio "file=voice.m4a; lang=de; title=Voice-over; default" \
    --subtitles "file=movie.de.ass; lang=de; title=Deutsch; default" \
    --subtitles "file=movie.en.srt; lang=en; title=English" \
    --font NotoSans-Regular.ttf
```

- **Language and title** belong to every track. Players choose by language and show the title in their menu. Without `lang=` the language comes from a name like `movie.de.srt`. A rare language that the tool does not know needs its three-letter code (`lang=kat`).
- **`default`** marks the track that comes on by itself: one audio track and at most one subtitle track. With a voice-over in the viewer's language, the subtitles on by default should be those without dialogue.
- **`forced`** marks subtitles only for what is said in a foreign language; many players show them unasked.
- **`track=0:a:1`** takes one track out of another film. **`encoding=cp1251`** is for old subtitle files that are not in UTF-8.
- **Fonts** attached with `--font` travel with the MKV. Subtitles refer to a font by its internal name, not by the name of its file. Attach only fonts whose licence allows it.
- **`--describe "0:a:0; lang=ja; title=Original"`** gives a track that the film already has another language or title.
- The original tracks stay, unless `--no-subtitles` or `--drop 0:a:1` says otherwise. `--no-subtitles` also leaves out the attached fonts: a player would use them for your subtitles, if the family has the same name. If your subtitles need those fonts, for example because they are the old ones with corrected times, drop the old tracks one by one instead (`--drop 0:s:0`). Whatever cannot be taken over is listed as "left out".
- **Is only one member of a font family attached**, such as the bold one, a player uses it for the normal text of your subtitles, too. Attach the missing members with `--font`.
- The tool writes a new file, checks it (tracks, length, number of picture packets, places of sound and subtitles) and only then puts it in place.

## A track is in the file, and the player does not play it

A player reads a film from the beginning and looks about a second ahead. Sound and subtitles therefore have to lie in the file next to their picture. What lies further behind comes too late: the film is silent, or a subtitle never appears. Tools that read the whole file, `ffmpeg` and `ffprobe` among them, find nothing wrong.

ffmpeg writes such files unasked when a subtitle stays on the screen for more than 10 seconds and others begin under it, or when one sound track of the film ends early. The tools here make it wait long enough and check the places afterwards.

- **A finished film**: `file_info.py movie.mkv --thorough` names the tracks that lie too far behind. `package_video.py movie.mkv -o movie.new.mkv` puts subtitles in their places without re-encoding.
- **ffmpeg called by hand**: add `-max_interleave_delta` with the length of the longest subtitle plus 10 seconds, in microseconds (`-max_interleave_delta 60000000` for 50 seconds). Do not use 0: then a large part of the film may stay in memory.

### Let a player play it

```
check_playback.py movie.new.mkv                          # a few telling places, about a minute
check_playback.py movie.new.mkv --at 4:07 --at 42:10     # these places
```

VLC plays the finished file without a window, at normal speed and with the tracks that are on by default. The tool compares what comes out with the file: is the sound there, does something new appear when a subtitle should begin? It cannot read, so an empty box still counts as a subtitle. Run it after every packaging; a preview does not replace it, because it takes the subtitles out of the file first. Let nothing heavy run at the same time, or the player falls behind and the result means nothing; the tool says so.

## Things that surprise in MP4

- Subtitles must not overlap in time: a second one would cut the first one off. The tool joins two at once into one, the upper one first.
- Styles and positions disappear: only the words are kept, and everything lands at the bottom.
- Subtitles that are pictures (Blu-ray, DVD) cannot go into MP4 and are left out.
- Sound such as FLAC, Opus or DTS is converted to AAC, because players of MP4 files do not understand it.
- Many programs switch the first subtitle track on even when it is marked as off; the tool corrects the mark inside the file.
- HEVC needs the mark `hvc1` for Apple devices, and the index at the start of the file so that a web page can play it while loading. Both are done automatically.

## How will it look?

```
preview_subtitles.py movie.mkv movie.de.ass -o preview.png                      # a dozen telling moments
preview_subtitles.py movie.mkv movie.de.ass 1:23 4:07 12:30 -o preview.png      # these moments
preview_subtitles.py movie.mkv 0:s:1 1:23 --width 1920 -o large.png             # a track of the film, in full size
```

The pictures come from a real player, VLC, which runs without a window, so positions, fonts and overlaps are what the viewer will see. Look at them after every change of style, for each language. `--zoom 0%:70%:100%:30%` shows only a part of the picture, `--font` tries a font before it is attached. The program names the fonts the player really used, and characters that no font has. A dozen pictures take up to half a minute and, with a 4K film, about 2 GB of memory.

| Symptom | Cause |
|---|---|
| empty boxes instead of letters | the font has no such characters and the player does not look for another; choose a font for that script or attach one |
| all styles gone | the player ignores ASS, or the file is MP4 |
| text in the wrong place | the script was made for another picture size (`PlayResX`, `PlayResY`) |
| two texts on top of each other | two tracks are on, or two cues have the same place |
| trails behind a moving text | some players do not redraw it properly; use a fade instead of movement |
| a text in the file that never appears | it lies in the file behind its picture, see above |
| letters bolder or wider than expected | the film has only the bold font of this family attached, see "Adding tracks" |

## Chapters

Chapters help in long films. `edit_video.py` makes them from the names of the pieces, or keeps those of the sources when no piece has a name. `package_video.py --chapters` takes them from a file with lines `0:00 Name`.
