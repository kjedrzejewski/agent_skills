# Sound

## Loudness

```
audio_tools.py loudness movie.mkv
audio_tools.py normalize lecture.mp4 -o lecture.level.mp4 --to -16
find_boundaries.py loudness movie.mkv 21:50-22:10        level every 0.2 s, for a single passage
```

Loudness is measured in LUFS, the way broadcasters do; a higher number (closer to zero) is louder. Peaks alone say little: a quiet recording can have loud clicks.

| Where | Usual target |
|---|---|
| broadcast in Europe | −23 LUFS |
| streaming platforms, web video | −14 to −16 LUFS |
| a film for watching at home | leave it as it is, unless parts differ from one another |

- One or two LU of difference go unnoticed, five are annoying.
- Normalising in two passes moves the whole track by one amount and keeps the difference between whisper and explosion. One-pass "dynamic" normalising flattens a film. `normalize` works in two passes; only peaks that would go above `--peak` (−1 dB) are softened.
- In a film every audio track is brought to the level, or only one with `--track 0:a:1`. The changed tracks are encoded again (AAC, or FLAC if they were lossless); the picture and everything else is copied.
- When joining parts, compare them first and correct only the odd ones.

## Taking a track out, putting one in

```
audio_tools.py extract movie.mkv --track 0:a:1 -o commentary.flac
package_video.py movie.mkv -o movie.new.mkv --audio "file=commentary.flac; lang=en; title=Commentary"
```

- `0:a:1` means "first file, audio, second track"; counting starts from zero.
- The name of the result chooses the format: `.flac` and `.wav` (16 bit) are for further work, `.m4a` (AAC) is small. A whole AAC track goes into `.m4a` unchanged, unless it begins later than the film.
- Do not convert a compressed track into another compressed format without need. `package_video.py` can also take a track straight from another film: `--audio "file=other.mkv; track=0:a:1"`.
- Extracted sound starts at time zero of the film even if the track began later, so it can be put back without shifting.
- `--start` and `--end` take out a passage; `--rate 16000 --mono` gives the form that programs for speech recognition expect.

## Sound and picture out of step

First find out which kind it is, by checking near the beginning **and** near the end:

| What you see | Cause | Remedy |
|---|---|---|
| the same shift everywhere | offset | shift the track by that amount |
| shift growing steadily | different speed, typically 25 against 23.976 | change the speed of the sound, not just its start |
| correct up to a point, then shifted | something was cut out or added | treat the parts separately |

`compare_releases.py` measures all three against a version that is right. A sound track is repaired with ffmpeg and then put in with `package_video.py`:

```
ffmpeg -i late.m4a -af "atrim=start=0.35,asetpts=PTS-STARTPTS" earlier.flac      0.35 s earlier
ffmpeg -i early.m4a -af "adelay=350:all=1" later.flac                             350 ms later
ffmpeg -i slow.m4a -af "atempo=25025/24000" faster.flac                           from 23.976 to 25 frames per second
```

A shift of up to about 40 ms is invisible; from about 80–100 ms speech looks wrong, sooner if the sound comes early.

## Channels

Keep a surround track as it is and add a stereo track next to it, if needed. Mixing down to stereo cannot be undone. Dialogue in surround sound sits mostly in the centre channel, which helps when only speech is wanted.
