# Looking at a file

## `file_info.py`

```
file_info.py movie.mkv
file_info.py movie.mkv --thorough      reads every packet and measures loudness (slower)
```

It prints a short description and a list "Watch out for":

| Finding | Why it matters |
|---|---|
| variable frame rate | cutting by frame numbers and joining go wrong; convert first or re-encode |
| picture and sound start or end at different times | a naive cut or copy shifts them against each other |
| neither picture nor sound towards the end | the file is incomplete, usually after an interrupted download; get it again |
| holes in the sound | programs that ignore them shift everything that follows; `audio_tools.py extract` fills them with silence |
| HDR or 10 bits per colour | a re-encoded piece must have the same, or the colours change at the join |
| interlaced or telecined picture | combs on moving edges; affects re-encoding and text recognition |
| non-square pixels, rotation | the picture is shown in another shape than its width and height suggest |
| bitmap subtitles (PGS, VobSub) | they are pictures: no search, no style, no simple conversion to text |
| track without a language | players cannot choose it by the viewer's preference |
| HEVC marked `hev1` in MP4 | Apple players do not open it; `hvc1` works everywhere, no re-encoding needed |
| keyframes far apart | cuts need longer re-encoded stretches, seeking is slow |
| repeated or missing frame times | the file was glued together from parts; count frames by time, not by number |
| track that lies in the file behind its picture (only with `--thorough`) | players do not find it in time: silence, or subtitles that never appear; `subtitles-in-files.md` says how to repair it |
| peaks above 0 dB, quiet or silent track (only with `--thorough`) | some players distort such peaks; `audio_tools.py normalize` lowers them, or raises a quiet track |

Without `--thorough` the times of frames and sound are checked at the beginning, in the middle and at the end of the file. That finds nearly everything in seconds, but not a single hole somewhere in between.

`--json` gives the same for further processing: a list with one object for each file.

A file that cannot be read at all, with a message such as `moov atom not found`, is damaged or incomplete. No tool here can repair it.

## `contact_sheet.py`

```
contact_sheet.py movie.mkv 83.5 1:27 2:03 -o sheet.png            chosen moments
contact_sheet.py movie.mkv --start 0 --end 600 --count 24 -o overview.png
contact_sheet.py movie.mkv --subtitles movie.srt -o lines.png     the middle of every subtitle
contact_sheet.py movie.mkv 83.5 --zoom 10%:75%:80%:20% --width 1400 -o detail.png
contact_sheet.py movie.mkv --start 10:00 --end 10:01 --count 99 --columns 5 -o second.png     every frame
```

`--zoom` takes x:y:width:height, in percent or in pixels of the picture. Every picture carries its time. What does not fit on one sheet (24 pictures, see `--columns` and `--rows`) goes to `overview_01.png`, `overview_02.png` and so on. One sheet of 12–24 pictures tells more than many single screenshots, and is cheaper to look at.

Text that software cannot read (handwriting, a slanted sign, tiny print) often becomes legible with `--zoom`.

## Times

All tools count seconds from the start of the file, the way a player shows them, and accept both `83.5` and `1:23.5`. A frame has a definite time: at 25 frames per second they lie 0.04 s apart, at 23.976 about 0.0417 s. `contact_sheet.py` shows the frame that is on the screen at the wanted moment and labels it with the time at which it appeared; `edit_video.py` rounds to the nearest frame and says so.
