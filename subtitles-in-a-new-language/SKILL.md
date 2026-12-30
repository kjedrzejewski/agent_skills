---
name: subtitles-in-a-new-language
description: Makes subtitles for a film, series, lecture or any recording in a new language from whatever is available - subtitles burned into the picture (hardsubs), soft subtitles in other languages, speech, text shown on screen, subtitles of other releases, glossaries and knowledge from the web. Reads picture and sound, builds a verified source text, settles names and speakers, translates, styles (SRT, ASS) and checks the result. Use it whenever the user wants to create, translate, extract, complete or fix subtitles, read text from video, transcribe and translate a recording, keep names consistent across episodes, or fit subtitles from another release - also when they only say "translate this movie for me", "I can't understand what they are saying" or mention captions, hardsubs, SRT or ASS files. Recording a spoken voice-over is the job of voice-over-from-subtitles; cutting, joining and packaging files is the job of working-with-video-files.
---

# Subtitles in a new language

A film and whatever comes with it turn into subtitles in the chosen languages: `movie.de.srt`, a styled version `movie.de.ass`, and a verified source text `movie.ja.checked.srt`.
All files share the same cue numbers and times. There can be several source and several target languages.

Commands below are relative to this skill's folder. Every tool explains itself with `--help`.

## What decides quality

1. **A reliable source text first, translation second.** A misread word translated smoothly looks fine, and nobody will ever notice it.
2. **Two independent witnesses for every line.** Text recognition confuses similar shapes, speech recognition confuses similar sounds. They fail differently, so their disagreements show where to look.
3. **Names settled before the first sentence.** An established equivalent beats an invention, and a glossary keeps every name the same from start to finish.
4. **It is known who speaks, to whom, and in what tone.** Grammatical forms, forms of address, subtitle colours and a later voice-over all depend on it.
5. **The unit of translation is the whole utterance**, not the single subtitle. A subtitle is only a slice of it on screen.
6. **Every step leaves a file.** The same command resumes interrupted work, and every decision can be checked later.

## What it needs

Python 3.10+, ffmpeg 5.1+, `numpy`, `pillow`; openai-whisper for speech; Vision (macOS) or PaddleOCR for text in the picture; VLC for previews. `python3 scripts/check_setup.py --source ja --target de` shows what is missing; do not install or download anything without the user's consent.

- **Speech recognition is the heavy part.** The default model, Whisper `large-v3`, is a one-time download of 3.1 GB and takes up to 12 GB of free memory (10 GB of graphics memory on an NVIDIA card). With less, use `--model turbo` (6 GB), `medium` (5 GB) or `small` (2 GB). Without a graphics card one hour of film takes over three hours, so say so before starting, or use `turbo`.
- PaddleOCR takes 1–2 GB per process for subtitles and up to 6 GB for whole pictures. Do not run it at the same time as speech recognition on a computer with 16 GB or less.
- PaddleOCR downloads up to 0.2 GB the first time it reads a language, also as the second reader next to Vision. Ask first, or use `--second-engine none`.
- No outside service is required. Web search helps with established names.
- For Chinese the small library `pypinyin` is useful, not required: with it a transcript is compared with the subtitles by sound, so characters that only sound the same are not reported.
- **The folder `shared`** holds code that all skills of the collection use. It lies next to this skill, or inside it. If it is missing, take it from https://github.com/kjedrzejewski/agent_skills

## When something is missing

Do not stop, and do not quietly switch to something worse.

1. **Look for another way that is already here**: programs, services that are set up, your own tools and connectors.
2. **Try it on a short, hard sample** and judge whether it is good enough for this language and this job.
3. **Offer the user the options**, best first: installing what is missing, another program or service that is already set up, a smaller speech model, reading short clips with your own eyes. For each say the quality to expect, the cost, what leaves the computer and what the user has to do.
4. **Wait for consent** before using a paid or outside service, installing or downloading anything, or delivering lower quality than expected. Meanwhile go on with everything that does not depend on it.

A table for every dependency, and an example of how to ask: `../shared/when-something-is-missing.md`. The final report says what was used instead, and what difference it makes.

## Before you start

Ask only what the files cannot tell. Assume the rest and say what you assumed.

| Question | Default |
|---|---|
| Which target languages? | the language the user writes in |
| Will there be a voice-over? | no; if yes, punctuation and tone matter more (step 5) |
| Is it part of a series or a known fictional world? | look it up; if so, read `references/series-and-long-projects.md` |
| Songs, advertisements, recaps, previews? | translate them all and mark their kind, so they are easy to leave out later |

## The route

### 1. Look at the material and read the sources → `references/1-sources.md`

```
python3 scripts/check_setup.py --source ja --target de     # what is installed, what is missing
python3 scripts/inspect_source.py movie.mkv                # tracks, subtitles, zones of text, suggested route
```

The inspection suggests the next commands. Usually it is one of these, best of all two at once:

| What there is | How to read it | Role |
|---|---|---|
| soft subtitles in the spoken language | `subtitle_files.py extract` | best base; measure the offset first |
| subtitles burned into the picture | `read_burned_subtitles.py --region …` | base; reliable spelling of names |
| bitmap subtitles (PGS, VobSub) | `subtitle_files.py extract --on-black`, then `read_burned_subtitles.py --mode bar` | base |
| speech only | `transcribe.py` | base; names and quiet places need checking |
| speech next to subtitles | `transcribe.py` | second witness; finds speech without a subtitle |
| signs, cards, captions, screens | `read_screen_text.py` | cues of their own |
| subtitles in another language (official, fan-made, machine) | `subtitle_files.py extract`, or a file next to the film | only a check of meaning and timing |

### 2. Build the canonical text → `references/2-canonical-text.md`

```
python3 scripts/cues.py create -o cues.json --base movie.ja.srt --lang ja --video movie.mkv \
        --source asr=movie.asr.srt --source en=movie.en.ass --screen screen.result.txt
python3 scripts/cues.py gaps cues.json --against movie.asr.json    # speech without a cue, cue without speech, differences
python3 scripts/cues.py fix cues.json fixes.txt
```

`screen.result.txt` holds the texts from the picture that are worth translating, chosen from the list `movie.screen.md`: rows `start | end | kind | left,top,right,bottom | text` under the heading `# screen`.
Settle every difference between the sources by looking at the picture (`contact_sheet.py` of `working-with-video-files` makes pictures from chosen moments) or listening again. Do not pick the version that merely sounds better.

### 3. Settle names and terms → `references/3-names-and-terms.md`

Copy `assets/templates/glossary.md` and fill it in **before** translating: people, places, organisations, concepts, recurring phrases. For each name look for an established equivalent
in the target language (official before fan-made). With several episodes, collect the terms of all of them first.

### 4. Settle speakers and tone → `references/4-speakers-and-tone.md`

```
python3 scripts/cues.py pitch cues.json                            # pitch of the voice in every cue
python3 scripts/cues.py sheets cues.json -o speakers/              # table of cues and labelled pictures
python3 scripts/cues.py speakers cues.json speakers/*.result.txt   # enter the findings
python3 scripts/cues.py number cues.json                           # from now on the numbers do not change
```

### 5. Translate → `references/5-translation.md`

```
python3 scripts/translation.py blocks cues.json --targets de -o translation/ --glossary glossary.md --notes notes.md
python3 scripts/translation.py status translation/                 # what is there, what is missing, what comes next
python3 scripts/translation.py review cues.json translation/       # a second pair of eyes: corrections only
python3 scripts/translation.py assemble cues.json translation/ --base movie
```

Something returns from an earlier film, such as a song, a recap or an advertisement? Add `--memory old.ja.srt:old.de.srt` to `blocks`. If the numbers and times must stay exactly as they are, add `--keep-times` to `assemble`. Translate from the canonical text, not from somebody else's subtitles. After the review, read everything once yourself, from beginning to end.

### 6. Give it a style → `references/6-styling.md`

```
python3 scripts/style.py colours cues.json -o style.json           # suggested colours for the speakers
python3 scripts/style.py make cues.json movie.de.srt --lang de --style style.json --version both -o movie.de.ass
```

This gives a full version and one without dialogue (only text from the picture and songs, for watching with a voice-over).
Plain SRT is enough when the film has no text on screen or the player does not know ASS.

**The film shows subtitles of its own?** Then the translation must not lie on top of them. ASS: say where they are, with `"burned_in"` or `"bars"` in `style.json`. SRT: `translation.py assemble … --dialogue-at top`.

### 7. Check and hand over → `references/7-final-check.md`

```
python3 scripts/check_subtitles.py movie.de.srt --lang de --source movie.ja.checked.srt --cues cues.json --video movie.mkv
python3 scripts/glossary.py check --source movie.ja.checked.srt --translation movie.de.srt --glossary glossary.md
```

Look at a dozen or more pictures with subtitles: the beginning, the densest dialogue, text on screen, the end. Use `preview_subtitles.py` of `working-with-video-files` or any player.

Hand over the files, what you assumed without asking, uncertain places with their times, and what could not be read. Do not call the result checked if a step was skipped.

## Only a subtitle file, no film

"Translate this SRT" needs only a part of the route: `cues.py create` with the file as `--base`, speakers and forms of address written by hand under `# speakers` in a file for `cues.py speakers` (from the notes or the text itself), the glossary, then steps 5 and 7 without `--video`. Use `--keep-times` if the translation has to match the file line by line.

## Working with helper agents

Split long material; do short material (up to about 150 cues) yourself, because handing work out costs more than doing it.

- Ready instructions are in `assets/agent-prompts/`: `terms.md`, `screen-text.md`, `speakers.md`, `translator.md`, `reviewer.md`. Give an agent the instruction, the notes, the glossary excerpt and its own file.
- An agent has two steps: read everything at once, write one result file. Agents that search for pictures and write scripts on their own use up their limit without a result.
- The result of each block is a separate file, so after an interruption only the missing blocks run again (`translation.py status`).
- A good arrangement: one translator per block, one reviewer for the whole, then your own reading. Check decisions made "from context" against the picture.

## More

- `references/languages.md`: reading speed, line length and pitfalls of particular languages; how to add one.
- `references/series-and-long-projects.md`: many episodes, a shared world, folder layout, resuming.
- `README.md`: a map of this skill and a quick start for people.
