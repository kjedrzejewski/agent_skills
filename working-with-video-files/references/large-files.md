# Large files and long operations

## What one hour of film needs

| Work | Time | Memory |
|---|---|---|
| `file_info.py` | seconds; with `--thorough` about half a minute | hardly any |
| `contact_sheet.py`, 24 pictures | seconds | 1 GB, in 4K 2 GB |
| `find_boundaries.py cuts` or `repeats`, first time | 2 to 4 minutes for each film | 1 GB, in 4K 2.5 GB |
| the same film again | seconds | under 0.5 GB |
| `find_boundaries.py silence`, `audio_tools.py loudness` | up to a minute for each track | hardly any |
| `audio_tools.py normalize` | 2 to 3 minutes | hardly any |
| `compare_releases.py` | 1 to 2 minutes; with `--by picture` as long as looking for cuts in both films | 0.5 GB, in 4K 2.5 GB |

A slow disk or a computer busy with other work can double the times. With little free memory the tools read fewer parts of a film at the same time, so they become slower instead of failing. For cutting and joining see [cutting-and-joining.md](cutting-and-joining.md#time-memory-and-disk).

Looking for cuts measures every frame once and keeps the result, about 7 MB for an hour of film, in the folder `video-skills` among the caches of the system (macOS `~/Library/Caches`, Linux `~/.cache`, Windows `%LOCALAPPDATA%`). It may be deleted at any time.

## Speed

- **Do not seek picture by picture.** Showing one frame of a compressed film means decoding everything since the last keyframe. A hundred separate seeks in 4K take minutes, one sequential pass over the same stretch takes seconds. The tools here decode in a few long stretches.
- **Hardware decoding** helps for 4K and HEVC; small pictures are faster on the processor. The tools try it and fall back by themselves. The variable `HWACCEL=none` switches it off when a driver misbehaves.
- **Read only what is needed**: a region instead of the whole picture, a smaller size, one frame in several, or only keyframes for an overview.
- Encoders already use all cores. Run one at a time; several decoders in parallel are fine.

## Memory

Running out of memory can freeze a whole computer. A raw 4K picture takes about 25 MB, so a minute of them does not fit anywhere. Pipe pictures through instead of collecting them, and count: processes × memory of each ≤ 60% of what is free. `safe_workers` in [system.py](../../shared/system.py) does this.

## Disk

- Cutting and joining need free space of twice the size of the result: once for the parts, once for the finished file. `--work` moves the parts to another disk.
- On drives formatted for exchange between systems (exFAT) every small file takes a whole block, often 128 KB, and macOS adds a hidden companion `._name` to each. Thousands of small pictures become gigabytes; keep them on the internal disk.
- Network and USB drives: work on the internal disk, copy the result.

## Interruptions

- Work in steps with files in between, written completely or not at all. Then an existing file means a finished step, and the same command continues.
- A laptop with a closed lid sleeps, and everything stops without an error message. Keep it open and plugged in, or do long work in parts.
- For anything longer than a few minutes show progress with the remaining time, so nobody has to guess whether it still works.

## Replacing files

Write the new file next to the old one, check it, then rename. Renaming within one disk is instant and cannot be interrupted halfway. If the old file is open in a player, finish the new one beside it and replace it when the player has closed.
