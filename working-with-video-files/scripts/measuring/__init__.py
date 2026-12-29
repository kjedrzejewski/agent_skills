"""What the looking and measuring tools share, one subject per module.

pictures    the picture visible at a given moment, with the shape the viewer sees
shots       every frame of a film measured once: hard cuts and black passages
repeats     the same scene in two films
timing      times of frames and sound packets, interlacing
sound       audio tracks, loudness, level from moment to moment, silence
watch_out   what in a file often causes trouble
playback    what a player really shows and plays

patterns    sound or picture as a pattern, and a way to find a piece of it in another film
passages    the parts that two films have in common, from the shifts between them
alignment   how two releases fit together: speed, passages, exact shifts
agreement   is the picture of two releases the same?
scrambling  a picture cut into pieces and put in another order

Used by file_info.py, contact_sheet.py, find_boundaries.py, audio_tools.py, compare_releases.py and
check_playback.py.
"""
