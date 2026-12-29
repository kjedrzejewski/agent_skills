# Step 6. Styling: position, colour, font

## Which format

| Format | What it can do | When |
|---|---|---|
| SRT | text, italics, top or bottom | the simplest; plays everywhere |
| ASS | position, colour, font, size, background, fading | text on screen, several speakers, songs |
| VTT | like SRT, for web pages | video in a browser |

ASS works in MKV files, in players built on the libass library. MP4 cannot hold it: only plain text at the bottom is left. Not every device shows the styles, so **always deliver SRT as well**.

### Which player shows what

| Player | Styled ASS in MKV |
|---|---|
| VLC, mpv, IINA | complete: positions, colours, attached fonts |
| Jellyfin in a browser | complete; other Jellyfin clients convert or burn the subtitles in |
| Infuse | yes, attached fonts in current versions |
| Plex | often burned into the picture while playing, which strains the server |
| built-in players of televisions | expect plain text; some show no ASS at all, SRT works |
| web browsers | only WebVTT (`subtitle_files.py convert movie.srt movie.vtt`) |

So include an SRT track, or put an SRT file next to the film, whenever the player is not known.

## What goes where

```
style.py make cues.json movie.de.srt --lang de --style style.json --version both -o movie.de.ass
```

| Kind | Place and look |
|---|---|
| dialogue | bottom centre, in the colour of the speaker |
| second person at the same time | top |
| voice from a radio or phone (`device`) | bottom, in italics; it makes way for people |
| song | bottom, or top while somebody speaks; italics, a colour of its own |
| title, narration card | under the original text, centred, with a gentle fade |
| name caption (`name`) | next to the original: name larger, function smaller |
| sign, screen, document | next to the original, on a half-transparent background |
| advertisement | muted |

Texts must not cover each other, nor the dialogue. The tool looks for a free place below the original, above it, beside it, then further away. It can do so only for cues with a `box`, the place of the original; the rest go to the bottom or the top. The field `position` (keys of a numeric keypad) asks for another place: `position=9` puts a song in the upper right corner.

**Two versions.** The full one, `movie.de.ass`, has everything. The one without dialogue, `movie.de.no-dialogue.ass`, has only text from the picture and songs; it is meant for watching with a voice-over, and then it should be the track that is on by default.

## Colours of speakers

```
style.py colours cues.json -o style.json      # a suggestion based on who talks to whom
style.py speakers cues.json --style style.json
```

- Give every important character one bright colour for the whole film or series. The one who talks most stays white.
- People who talk to each other must differ clearly; `speakers` lists partners who share a colour.
- People without a colour of their own are light grey, and two of them in one conversation get different greys. More than about eight colours stops helping.
- Some viewers do not see colour differences, so colour may support, never replace, what the text says.

## Fonts

A font without the needed characters shows empty boxes, and not every player looks for a substitute (VLC on a Mac, for example, falls back to a font without Chinese or Japanese characters). The tool picks a font by script from `languages.json`. Two further safeguards:

- attach the font to the MKV (`package_video.py --font`) if its licence allows it; the Noto family covers almost all scripts and allows it,
- look at every language version in a real player, not only at the text file.

Right-to-left scripts and mixed lines (a Latin name inside Arabic or Chinese text) deserve a look of their own.

## Black bars with burned-in subtitles

If the original subtitles are burned into black bars above or below the picture, the translation can lie on the same bar on a black rectangle: it replaces the foreign text instead of covering it halfway. Set the bars in `style.json`, in pixels of the film or in percent:

```
{"bars": {"top": "0:0:1920:140", "bottom": "0:940:1920:140"}}
```

If the original text is burned into the picture itself, tell the tool where it is, for example `{"burned_in": "5%:80%:90%:18%"}`; the `--region` suggested by `inspect_source.py` fits here too. Dialogue then stands just above it. Do not cover it with a rectangle, because that hides the film.

## Settings

Your `style.json` needs only the fields that differ from [assets/style.json](../assets/style.json), which explains all of them: sizes, colours, outlines and backgrounds for each kind, the colours of speakers and the bars. Sizes refer to a 1920×1080 layout; players scale them to the actual picture.
A single cue gets another style through its field `style` (`12 | style=title` under `# fields` in a file for `cues.py fix`). Run `style.py make` again after every change, with `--overwrite`.
