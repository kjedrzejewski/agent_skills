# Step 5. Mixing and putting the voice into the film

## Loudness

`voice_over.py mix` measures both tracks (EBU R128) and sets the voice **as loud as the original was before it was lowered**. Films differ by more than 10 dB in loudness, so a fixed level is right for one film and wrong for the next.

| Setting | Meaning | Default |
|---|---|---|
| `--level` | loudness of the voice against the original, in LU | 0 |
| `--duck` | how much quieter the original gets under the voice, in dB | −12 |

- The original goes down gently shortly before the voice and returns slowly after it. In pauses shorter than about a second it stays low; otherwise it pumps up and down audibly. In longer ones it returns, also inside a sentence, where the voice waits for the person on screen.
- With music or effects important to the scene, try `--duck -9`; with loud original speech, `--duck -15`.
- Limiters guard against distortion on the voice and on the sum.

The original sound is lowered, not removed. Separating speech from music by software leaves artefacts and takes away the actors' emotion, which is the very thing a voice-over leaves to them.

## The file

```
voice_over.py embed movie.voice -o movie.voice-over.mkv \
        --subtitles "file=movie.de.no-dialogue.ass; title=Deutsch, signs only; default" movie.de.ass
```

- **Track 1, default**: the voice over the quieter original. **Track 2**: the original, untouched.
- The picture is copied bit by bit; other tracks, chapters, fonts and the cover picture are kept. The subtitles the film already has stay as well, after the one marked with `default`; `--no-subtitles` leaves them out, together with the fonts attached for them.
- **Subtitles**: with a voice-over, the version without dialogue (only signs, cards and songs) should be on when the film starts: mark it with `default`. Add the full version as a second track. The language is taken from the name of the file; `lang=` and `title=` say something else.
- **Names**: `--voice-title` for the new track, `--title` for the film, `--describe "0:a:0; lang=ja; title=Original"` for a track the film already has. `--font` attaches a font that the added subtitles need.
- MKV keeps styled subtitles. MP4 plays on more devices but shows subtitles as plain text.
- An existing result is replaced only with `--overwrite`, only after the new one is complete and checked, and never while a player has it open.

For anything beyond this (several voice-overs, chapters, joining episodes) use `working-with-video-files`.

**Then let a player play it.** A track can be complete and still stay silent in a player. `check_playback.py movie.voice-over.mkv` of `working-with-video-files` plays a few places in VLC and says whether sound and subtitles really come.

## Last listening

Listen on headphones and on small speakers:

1. the beginning: does the first sentence start in the right place, at the right loudness,
2. the densest dialogue: can you follow who is speaking,
3. a quiet scene: is the voice not too loud, does the background not jump,
4. music and a song: is there no voice where there should be none,
5. the end: does the voice finish before the film does.
