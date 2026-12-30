# Voice-over from subtitles

Takes a film with subtitles and adds a voice that reads the translation over the quieter original, as in documentaries. Works for every language ElevenLabs can speak.

**You get**: `movie.voice-over.mkv` with two sound tracks (the voice over the original, and the original alone), and the time of every spoken word.

## How it works

```mermaid
flowchart LR
    script["script written<br/>for speaking"] --> recording["recording,<br/>scene by scene"]
    recording --> listening["checking<br/>by listening"]
    listening --> fitting["fitting to<br/>the actors"]
    fitting --> mixing(["mixing with<br/>the original"])
```

Whole scenes are recorded at once, so the voice flows. A sentence that is misread or too long goes back to the script. Every sentence then returns to the moment when the actor speaks. The picture is not touched.

## Quick start

With Claude: "Add a German voice-over to movie.mkv, here are the subtitles". Claude follows [SKILL.md](SKILL.md) and asks before anything costs money.

By hand, from the folder of the skill:

```
python3 scripts/check_setup.py                                    what is installed, what is missing
python3 scripts/voice_over.py new movie.voice --subtitles movie.de.srt --video movie.mkv --lang de --voice VOICE_ID
python3 scripts/voice_over.py status movie.voice                  what is done, what comes next
python3 scripts/self_test.py                                      a one-minute trial, without any cost
```

## What it needs

`check_setup.py` says what is missing and how to install it on this system (macOS, Linux, Windows).

| | |
|---|---|
| **Programs** | Python 3.10+, ffmpeg 5.1+, `numpy` |
| **The voice** | [ElevenLabs](https://elevenlabs.io), an outside, paid service |
| **For checking the recordings** | openai-whisper, recommended; it finds misread words |
| **Memory** | under 1 GB for recording and mixing. Checking takes the largest Whisper model that fits into free memory: 12 GB for `large-v3`, 5 GB for `medium`, 2 GB for `small` |
| **Computing power** | any computer with 4 processor cores; a graphics card is not required. Only the check of the recordings is heavy: an Apple chip or an NVIDIA card makes it several times faster |
| **Disk** | the size of the film once more, and up to 3.1 GB for the speech model, downloaded at first use |

**Cost**: about $2 for the voice and $8–10 worth of work of the language model for one hour of film, or nothing extra for the model with a subscription. The [overview](../README.md#the-tested-setup) shows the steps and other ways.

### ElevenLabs

- Set it up with an account and a key that is allowed to do text to speech, in the variable `ELEVENLABS_API_KEY`.
- Only the text of the script is sent there, never the film or its sound.
- It charges per character. The number of characters is shown first, and nothing is recorded until you agree. A scene that has not changed is never paid for twice.
- Without it, everything up to the recording still works. For another voice see [when something is missing](../shared/when-something-is-missing.md).

## What is where

| | |
|---|---|
| [SKILL.md](SKILL.md) | the whole route on one page |
| **references/** | **details, one file per step** |
| [1-voice.md](references/1-voice.md) | choosing a voice, ElevenLabs, cost |
| [2-script.md](references/2-script.md) | from subtitles to a text that is good to hear |
| [3-recording-and-listening.md](references/3-recording-and-listening.md) | recording, finding and repairing errors |
| [4-fitting.md](references/4-fitting.md) | how sentences are placed, settings, the report |
| [5-mixing-and-embedding.md](references/5-mixing-and-embedding.md) | loudness, tracks, last listening |
| **assets/agent-prompts/** | ready instructions for an agent who writes the script, and for one who checks its sense |
| **scripts/** | **tools** |
| `check_setup.py`, `self_test.py` | is everything installed, and does it really work here |
| `voice_over.py` | the one command, with all the steps |
| `steps/` | the code of the individual steps; `stand_in.py` imitates ElevenLabs in the self test, so that nothing is paid |
| `common/` | finds [shared](../shared), the code used by all three skills |
| **evals/** | example tasks with a description of a good result |

## The working folder

Everything about one film is in one folder, here `movie.voice/`:

| | |
|---|---|
| `voice_over.json` | settings: voice, fitting, loudness |
| `script.txt`, `script.srt` | the script, made to be read and edited by people, and the subtitles its numbers belong to |
| `comparison.md` | original, subtitles and voice side by side, for checking the sense |
| `recordings/` | recorded scenes; keep them, they have cost money |
| `plan.json`, `words.json` | where every sentence and every word is |
| `mix.m4a` | the finished track |

## Related skills

`subtitles-in-a-new-language` makes the subtitles this skill starts from. `working-with-video-files` cuts, joins and packages the result.
