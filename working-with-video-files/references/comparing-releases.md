# Comparing two releases of the same material

Subtitles, a voice-over or a better picture often come from another release. Before anything is combined, find out how the two differ.

```
compare_releases.py mine.mkv theirs.mkv
```

The result is a table of matching stretches. A is the first file, B the second one; the offset is what has to be added to a time in A to get the time in B:

```
  B 0:00.00 – 0:03.20  only in B (3.20 s)
  A 0:00.00 – 20:00.00  =  B 0:03.20 – 20:03.20   offset +3.200 s
  A 20:00.00 – 24:00.00  only in A (240.00 s)
  A 24:00.00 – 45:10.00  =  B 20:03.20 – 41:13.20   offset -236.800 s
Picture: the same in 12 of 12 places, in step with the sound
```

A passage that only one file has is often black, a logo or an advertisement; `contact_sheet.py` or `find_boundaries.py cuts` shows what it is, so that you can tell the user why the two differ.

Below the table stand the commands that move subtitles in both directions. `--json` gives the same data for another program. The exit code is 1 when the files have nothing in common.

| Pattern | Meaning | What to do with subtitles |
|---|---|---|
| one offset throughout | different opening screens | shift by that amount |
| offset grows evenly | different speed, 25 against 23.976 frames per second | scale the times, then shift |
| offset jumps | scenes cut or added, advertising breaks | shift each stretch separately |
| hardly any match | another dub, another cut, or a rearranged file | see below |

The comparison uses the sound, because it survives a different size, quality and crop of the picture. In up to 12 places it also checks that the pictures agree.

| Situation | What to add |
|---|---|
| several audio tracks | nothing if both files have a track in the same language; otherwise `--track-a 0:a:1`, `--track-b 0:a:0` |
| **different dubbing** | usually nothing, because music and effects are the same; if the tool finds nothing in common, `--by picture` |
| a file without sound, or with other music | `--by picture`; it has to look at every frame, so it takes much longer, and the offset is exact to a frame, not to a millisecond |

## Moving subtitles over

```
subtitle_files.py shift theirs.srt -o mine.srt --by -3.2
subtitle_files.py shift theirs.srt -o mine.srt --times 25/23.976 --by 0.4
subtitle_files.py shift theirs.srt -o mine.srt --by -3.2 --from 20:00 --by out --from 24:00 --by -243.2
```

(`subtitle_files.py` belongs to `subtitles-in-a-new-language`.) `--from` starts a stretch with its own offset, and `--by out` leaves out the subtitles of a part that the other release does not have. `compare_releases.py` prints the ready command for both directions. Afterwards check the first and the last line against the picture.

## Rearranged files

Some copies uploaded to video sites have the picture cut into short pieces of equal length and put in another order, while the sound runs normally. A single picture looks right, yet nothing fits in time.

```
compare_releases.py scrambled suspicious.mp4
```

In an ordinary film hard cuts fall at random moments. In a rearranged one they fall on a regular grid, and the picture before such a cut goes on in another piece. The tool checks both in the first 15 minutes and says how long the pieces are; the exit code is 1 when the picture is scrambled. Do not build subtitles, cuts or a voice-over on such a file; look for another release.
