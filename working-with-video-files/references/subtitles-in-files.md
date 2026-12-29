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
- The original tracks stay, unless `--no-subtitles` or `--drop 0:a:1` says otherwise. `--no-subtitles` also leaves out the attached fonts: a player would use them for your subtitles, if the family has the same name. Whatever cannot be taken over is listed as "left out".
- After writing, the tool checks that every sound track lies in the file next to its picture. A track written behind the picture has the right content and length, and still a player stays silent.
- The tool writes a new file, checks it (tracks, length, number of picture packets) and only then puts it in place.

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

## Chapters

Chapters help in long films. `edit_video.py` makes them from the names of the pieces, or keeps those of the sources when no piece has a name. `package_video.py --chapters` takes them from a file with lines `0:00 Name`.
