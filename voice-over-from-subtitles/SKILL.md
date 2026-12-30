---
name: voice-over-from-subtitles
description: Records a voice-over from subtitles and puts it into the film - one voice, or a few, reading the translation over the quieter original sound, as in documentaries and interviews with foreign guests. Turns subtitles into a script written for speaking, records whole scenes with ElevenLabs, checks the recordings by listening, fits them to the original line by line, balances loudness, adds the track to the file and keeps the time of every spoken word. Works for any language. Use it whenever the user wants a voice-over, a narrator, a spoken translation or subtitles read aloud, wants speech synthesised in step with a video, or needs to fix timing, tone, loudness or pronunciation of such a recording - also when they only say "I don't want to read subtitles". Making the subtitles is the job of subtitles-in-a-new-language; cutting and joining files is the job of working-with-video-files.
---

# Voice-over from subtitles

A film with subtitles becomes a film with a voice: `movie.voice-over.mkv` has a first, default track with the voice over the quieter original, and a second track with the untouched original. The picture is copied, not re-encoded.

Commands below are relative to this skill's folder. Every step explains itself with `--help`.

## What decides quality

1. **One scene is one recording.** The voice then flows through the whole conversation. Sentences recorded one by one each start anew, and the result sounds chopped.
2. **The script is written for speaking.** Subtitles stay complete; the voice says the same thing more briefly, in whole utterances instead of slices of text.
3. **The original stays audible.** The voice enters a moment after the actor, so the emotion comes from the actor and the meaning from the voice.
4. **Shorten, do not squeeze.** Speech sped up by more than about 15% sounds hurried. If a sentence does not fit, the text is too long.
5. **Tone changes with the scene, not with every line.** One tone tag at the turn of a mood is enough.
6. **No money without consent.** Say how many characters and what cost before recording. An unchanged scene is never recorded, or paid for, twice.
7. **Every recording is listened to before it goes into the film.** Voices misread words, above all at the start of a scene.

## What it needs

Python 3.10+, ffmpeg 5.1+, `numpy`, ElevenLabs for the voice, and openai-whisper for checking the recordings. `python3 scripts/check_setup.py` shows what is missing; do not install or download anything without the user's consent.

- **ElevenLabs** is an outside, paid service. It needs an account, a key in `ELEVENLABS_API_KEY` and an internet connection, and it receives the text of the script. The film and its sound stay on the computer.
- **Checking the recordings** uses Whisper. It picks the largest model that fits into free memory: `large-v3` needs 12 GB and a one-time download of 3.1 GB, `medium` 5 GB, `small` 2 GB. A graphics card is not required, but it makes checking several times faster.
- **The folder `shared`** holds code that all skills of the collection use. It lies next to this skill, or inside it. If it is missing, take it from https://github.com/kjedrzejewski/agent_skills

## When something is missing

Do not stop, and do not quietly switch to something worse.

1. **Look for another way that is already here**: programs, services that are set up, your own tools and connectors.
2. **Try it on a short, hard sample** and judge whether it is good enough for this language and this job.
3. **Offer the user the options**, best first: adding the key (in the variable `ELEVENLABS_API_KEY`, or in a file named in `ELEVENLABS_API_KEY_FILE`, never in the chat), another speech service or connector that is already set up, the script now and the voice later. For each say the quality to expect, the cost, what leaves the computer and what the user has to do.
4. **Wait for consent** before using a paid or outside service, installing or downloading anything, or delivering lower quality than expected. Meanwhile go on with everything that does not depend on it.

A table for every dependency, and an example of how to ask: `../shared/when-something-is-missing.md`. The final report says what was used instead, and what difference it makes.

For a voice the trial is a sample of the hardest scene, 15–30 seconds: right accent, no misread words, no monotony. Mechanical voices, such as those built into a system, are good for trying out script and timing, not for a finished film.

## Before you start

| Question | Default |
|---|---|
| Which voice? | let the user hear two or three short samples of the hardest scene |
| May it cost money, and how much? | nothing paid until the user agrees to a stated amount |
| One voice or several? | one for the whole film; the same one for a whole series |
| Are songs, advertisements and signs read? | songs no; advertisements yes; signs only when the scene depends on them |
| A film, or one person who talks for minutes? | film; for a lecture or an interview set `"lag"` in `voice_over.json` to about 1 second before writing the script |

You need finished subtitles in the language of the voice (SRT). If there is a `cues.json` from `subtitles-in-a-new-language`, give it too: it tells who speaks, in what tone, and what is a song or a sign.

## The route

### 1. Set up and choose a voice → `references/1-voice.md`

```
python3 scripts/check_setup.py
python3 scripts/voice_over.py new movie.voice --subtitles movie.de.srt --video movie.mkv --cues cues.json \
        --lang de --voice VOICE_ID
```

The folder `movie.voice/` keeps everything: settings (`voice_over.json`), the script, recordings and results. `voice_over.py status movie.voice` always tells what is done and what comes next.

One film of a series? Add `--earlier "episodes/*/voice"`: a scene with the same subtitles as in an earlier film, such as an advertisement, is taken from there with its recording.

### 2. Write the script → `references/2-script.md`

`new` leaves a draft in `movie.voice/script.txt`: subtitles joined into utterances, with times, speakers and tone in comments. **Rewrite it for speaking.** This is where most of the quality comes from.

```
== S05 Aya asks about the letter
52-53 | Warum gerade ich?
+54 | [worried] Ich kann doch gar nichts.
- 69 | a cry, stays in the original
```

```
python3 scripts/voice_over.py check movie.voice      # every line covered? expected delays? characters and cost?
```

Read the whole script once in order before recording: a correction afterwards means recording the scene again.

**Then somebody else checks the sense.** After rewriting nothing in the script shows what was shortened, and a sentence that says something else sounds as good as any other:

```
python3 scripts/voice_over.py compare movie.voice                       # original, subtitles and voice side by side
python3 scripts/voice_over.py correct movie.voice movie.voice/script.fixes.txt    # the answer of the checker
```

The instruction for the checker is `assets/agent-prompts/script-checker.md`. A short script you can compare yourself.

Lines were added to the subtitles after the script was written? `voice_over.py renumber movie.voice` gives the script their new numbers, and all recordings stay valid.

### 3. Record and listen → `references/3-recording-and-listening.md`

```
python3 scripts/voice_over.py record movie.voice --only S05 --yes    # a trial of the hardest scene
python3 scripts/voice_over.py record movie.voice --yes               # the rest, after the user agrees to the cost
python3 scripts/voice_over.py listen movie.voice                     # speech recognition compares recordings with the script
```

`--yes` means the user has agreed to the cost you stated. Without it, `record` only reports the price.

### 4. Fit to the original → `references/4-fitting.md`

```
python3 scripts/voice_over.py fit movie.voice
```

Recordings are cut between sentences, and each sentence returns to its place. Read the report: "too late" means the text should be shorter, there or just before.

### 5. Mix and put into the film → `references/5-mixing-and-embedding.md`

```
python3 scripts/voice_over.py mix movie.voice
python3 scripts/voice_over.py embed movie.voice -o movie.voice-over.mkv \
        --subtitles "file=movie.de.no-dialogue.ass; title=Deutsch, signs only; default" movie.de.ass
```

MKV or MP4? MP4 if the film is one and the subtitles are plain, MKV for styled subtitles. If there is only one complete subtitle file, add it without `default`: it is there when wanted, and the voice does the talking.

Watch at least three places in a player: the beginning, the densest dialogue and a quiet scene. `check_playback.py` of `working-with-video-files` lets VLC play the finished file and says whether sound and subtitles really come. If you cannot hear or watch, say so in the final report, and name the numbers that were checked instead: delays, overlaps, loudness, differences found by `listen`. Then tell the user what the recording cost, what was left without a voice, and which sentences start noticeably late.

## Working with helper agents

The script of a long film can be written by agents in parts; the instruction is `assets/agent-prompts/script-writer.md`. Split only between scenes. One other agent checks the sense of the whole (`script-checker.md`). Afterwards read the whole script yourself, because the listener hears it as one story told by one person.

## More

`README.md` has a map of this skill and a quick start for people.
