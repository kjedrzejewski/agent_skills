# Code shared by the skills

The tools of all three skills use these modules. The folder has to lie next to the folders of the skills, or inside one of them; each skill finds it through its `scripts/common/`.

| Module | What it does |
|---|---|
| `media.py` | ffmpeg and ffprobe, frames and sound as arrays, times and regions |
| `subtitles.py` | reads and writes SRT, VTT and ASS files |
| `languages.py`, `languages.json` | what differs between languages: codes, reading speed, line breaks, fonts |
| `speech.py` | speech to text with openai-whisper |
| `sounds.py` | how a text sounds, for comparing it with what was heard |
| `tracks.py`, `packaging.py`, `mp4_switches.py` | tracks inside films: finding them, adding new ones without touching the picture |
| `interleaving.py` | sound and subtitles in the file next to their picture, so that players find them in time |
| `results.py` | long ffmpeg jobs with a progress line, putting a finished file in its place |
| `system.py` | files, console, progress, memory, finding the right Python |
| `requirements.py` | the report of what is installed and what is missing |
| `sample.py`, `trial.py` | generated clips and steps for the self tests |

[when-something-is-missing.md](when-something-is-missing.md) says what to do when a program, a service or a key is not there.

A new language is one new line in [languages.json](languages.json); the field `about` in that file explains the columns.
