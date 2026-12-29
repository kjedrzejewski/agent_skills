# Agent skills: subtitles, voice-overs, video files

Three skills for Claude and other agents. Together they cover the way from a film in a foreign language to a film one can understand.

| Skill | What it does |
|---|---|
| [subtitles-in-a-new-language](subtitles-in-a-new-language) | reads text from picture and sound, translates, styles and checks subtitles |
| [voice-over-from-subtitles](voice-over-from-subtitles) | records a voice that reads the translation over the quieter original |
| [working-with-video-files](working-with-video-files) | inspects, cuts, joins, compares and packages video files |

```mermaid
flowchart LR
    film(["foreign film"]) --> subtitles["subtitles"]
    subtitles --> voice["voice-over"]
    voice --> video["video file"]
    video --> result(["film with subtitles<br/>and a voice"])
```

Each skill also works alone: subtitles without a voice-over, or just a cut in a video file.

## Installing

The skills share code in the folder [shared](shared), so keep them together. One of these is enough:

| Way | How |
|---|---|
| for one project | `git clone https://github.com/kjedrzejewski/agent_skills .claude/skills` in the folder of the project |
| for all your projects | copy the folders of the skills and `shared` to `~/.claude/skills/` |
| as a plugin with three skills | clone the repository and start `claude --plugin-dir <folder of the repository>` |

Other agents: point them to the `SKILL.md` of the skill that fits the task.

A single skill works too if a copy of `shared` lies inside its folder.

Then see what the computer has and try the tools on a generated clip:

```
python3 working-with-video-files/scripts/check_setup.py
python3 working-with-video-files/scripts/self_test.py
```

## What they need

`check_setup.py` in every skill shows what is already there and how to install the rest on this system. The tools run on macOS, Linux and Windows and install no programs by themselves.

### Programs

| Program | Needed for | |
|---|---|---|
| Python 3.10+, ffmpeg 5.1+, `numpy`, `pillow` | everything | required |
| [openai-whisper](https://github.com/openai/whisper) | transcripts, checking recorded voices | for spoken text |
| Vision (built into macOS, needs the free Command Line Tools) or [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | subtitles and signs in the picture | for text in the picture |
| [VLC](https://www.videolan.org) | previews of styled subtitles | recommended |

If one of them is not available, or you prefer something else, the agent can bridge the gap: the tools work with plain files. [When something is missing](shared/when-something-is-missing.md) says what a replacement has to deliver.

### Computing power and memory

A graphics card is not required. Speech recognition decides what is comfortable; everything else runs on an ordinary laptop.

| | Enough to work | Comfortable with the default settings |
|---|---|---|
| processor | 4 cores | 8 cores or more |
| graphics | none | Apple chip, or an NVIDIA card with 10 GB |
| memory | 8 GB, with the speech model `small` | 24 GB, or 16 GB if little else is running; 32 GB when several heavy steps should run at once |
| free disk | 5 GB, plus twice the size of the film | the same, on an internal disk |

By default, films are transcribed with the largest Whisper model, because it makes the fewest mistakes. A smaller one is chosen with `--model`:

| Whisper model | Download, once | Memory (main, or on the graphics card) | Speed |
|---|---|---|---|
| `large-v3` (default) | 3.1 GB | up to 12 GB; 10 GB on an NVIDIA card | 1 |
| `turbo` | 1.6 GB | up to 6 GB | about 8 times faster, nearly as accurate |
| `medium` | 1.5 GB | up to 5 GB | about 2 times faster |
| `small` | 0.5 GB | up to 2 GB | about 4 times faster |

Rough time for transcribing one hour of film:

| Computer | `large-v3` | `turbo` | `small` |
|---|---|---|---|
| NVIDIA card of the middle class | 11 min | 2 min | 3 min |
| Apple chip | from 10 min on the fastest to about an hour on the basic ones | several times less | a few minutes |
| processor with 8 cores, no graphics card | over 3 hours | about 1 hour | half an hour |

The time for the NVIDIA card (RTX 3070 Ti) with `large-v3` and for the processor (Core i7-12700K) with `small` comes from a [published comparison](https://github.com/SYSTRAN/faster-whisper#benchmark), converted to one hour of film. The other values are estimates from the size and the [published speed](https://github.com/openai/whisper#available-models-and-languages) of the models. Real times depend on the film and the computer.

PaddleOCR, which reads text from the picture, takes 1 to 2 GB for each process when it reads subtitles and up to 6 GB when it reads whole pictures. It downloads about 0.2 GB once. Vision needs less than 1 GB and downloads nothing. The tools start only as many processes as fit into free memory.

### Outside services

Everything except the paid voice runs on the computer itself.

| Service | What for | Account and cost | What is sent there |
|---|---|---|---|
| [ElevenLabs](https://elevenlabs.io) | recording a voice-over; not needed for subtitles and video files | account and key (`ELEVENLABS_API_KEY`), paid per character; the price is shown before every recording | the text of the script |
| servers of OpenAI and PaddleOCR | downloading a model at its first use; afterwards it works offline | free, no account | nothing of yours |
| web search | established names of characters and places | the agent's own tool | the names that are looked up |

The film, its sound and its pictures are not uploaded by the tools. What the agent itself reads (texts, contact sheets) is part of your conversation with it.

## Tested setup, costs and alternatives

### The tested setup

**One hour of film costs about $62 in total**: subtitles in one language and a voice-over, with review and corrections. About $60 of it is the work of Claude at API prices and $2 the recorded voice; everything else is free. Subtitles alone come to about $50. With a Claude subscription, only the $2 for the voice are paid extra.

These skills were made for, and tested with, this set of tools:

| Job | Tested with | Price | One hour of film |
|---|---|---|---|
| the agent's work: reading, deciding, translating, writing | Claude Code with Claude Opus 5.6 | $4 per million tokens in and $20 out, or a Claude subscription | $60 ($50 for subtitles, $10 for the voice-over) |
| the voice | ElevenLabs API, model Eleven v4 | $0.08 per 1,000 characters | $2 |
| text from the picture | Vision (built into macOS) and PaddleOCR 3.5, on the computer | free | $0 |
| speech to text, checking recorded voices | openai-whisper with the model `large-v3`, on the computer | free | $0 |
| video and sound | ffmpeg 8.1 | free | $0 |
| previews of subtitles | VLC 3.0 | free | $0 |
| **total** | | | **about $62** |

The figures are for a film with a lot of dialogue, one source and one target language; every further language adds about $8 for subtitles. Prices of December 2026, without tax. The computer used was a Mac with an Apple chip and 64 GB of memory.

#### Where the cost comes from

The same hour of film, step by step: about 1,000 subtitles and 22,000 characters of voice-over. The work of Claude is given at API prices; with a subscription it counts towards the limits of the plan instead.

| Step | Done with | Work of Claude | Services |
|---|---|---|---|
| reading subtitles from the picture | Vision or PaddleOCR; Claude looks at doubtful places | $1–2 | – |
| transcribing the sound | Whisper | under $1 | – |
| coherent subtitles in the source language | | | |
| · text, gaps, signs | Claude | $10 | – |
| · names and terms, with web search | Claude | $9 | – |
| · who speaks, to whom, in what tone | Claude, looking at pictures | $17 | – |
| translation, review, last reading | Claude | $12; every further language $8 | – |
| **subtitles** | | **about $50** | **$0** |
| script of the voice-over | Claude | $3 | – |
| recording and mixing | ElevenLabs, ffmpeg | $1–2 | $1.80 |
| checking and correcting the recording | Whisper, Claude, some sentences recorded again | $3–4 | $0.20 |
| **voice-over** | | **about $10** | **about $2** |

These are typical values; half or twice as much is possible, depending on the film and on how thoroughly the agent works.

### Alternatives

**Not tested with these tools.** The figures are estimates from price lists and documentation of December 2026. An alternative has to be connected by the agent; [when something is missing](shared/when-something-is-missing.md) says which files it has to deliver.

| Job | Alternative | Cost for one hour of film | Compared with the tested setup |
|---|---|---|---|
| language model, with voice-over | Claude API, Opus 5.6 ($4 per million tokens in, $20 out) | about $60 | the same quality, paid by use instead of a subscription ($20, $100 or $200 a month) |
| | Claude API, Sonnet 5.6 ($2 in, $10 out) | about $30 | cheaper, somewhat weaker |
| | models of the same class from OpenAI or Google, by API or in their subscriptions | similar; smaller models half as much or less | the instructions are not tuned to them |
| | an open model on the computer, such as Gemma 4 31B | $0 | needs 20 GB of memory or more for the model alone, translates noticeably worse |
| text from the picture | Google Cloud Vision, Amazon Textract, Azure ($1.50 per 1,000 pictures) | $1.50 for one picture per subtitle, over $20 for every sampled picture | no strong computer needed; the pictures leave the computer |
| speech to text | Whisper `large-v3` as a service (Groq) | $0.11 | the same model without a strong computer; the sound leaves the computer |
| | ElevenLabs Scribe, Azure batch, Deepgram, Amazon Transcribe | $0.18–0.36 | as above, another model |
| | Google Cloud Speech-to-Text | $0.96 | as above, another model |
| | a rented computer with a graphics card ($0.30–1.30 an hour) | $0.10–0.25 | the same programs, plus the time to set it up |
| the voice | Azure neural voices | $0.33–0.48 | cheaper; how natural they sound has to be tried |
| | Google Chirp 3 HD, Amazon Polly generative | $0.66 | as above |
| | a narrator in a studio | from about $600 | a human performance |
| translation | a translation company | from about $600 | human work, without the steps before it |

### Subscription or payment by use?

A Claude subscription (Pro $20, Max $100, Ultra $200 a month) has no price per film, but a five-hour and a weekly limit. Interrupted work goes on when the limit is renewed, because every step leaves its result on the disk. It pays off from the first or second film a month. Payment by use suits a single film, or many films at the same time.

### Paying less

- Leave out the step "who speaks" when the target language does not need it (English, for example) and there will be no voice-over. It is the most expensive one.
- In a series, names, songs and recurring lines are paid for once.
- Use few helper agents: each of them reads the instructions, the notes and the glossary again.
- Let a smaller model do mechanical work, such as choosing signs, and the best one the translation.
- Record only when the script is final. One changed sentence means recording its scene again.

Price lists: [Claude API](https://platform.claude.com/docs/en/about-claude/pricing), [Claude plans](https://claude.com/pricing), [ElevenLabs API](https://elevenlabs.io/pricing/api), [Groq](https://console.groq.com/docs/models), [Azure Speech](https://azure.microsoft.com/en-us/pricing/details/speech/), [Google Cloud Vision](https://cloud.google.com/vision/pricing), [Google Speech-to-Text](https://cloud.google.com/speech-to-text/pricing), [Google Text-to-Speech](https://cloud.google.com/text-to-speech/pricing), [Amazon Polly](https://aws.amazon.com/polly/pricing/), [Amazon Transcribe](https://aws.amazon.com/transcribe/pricing/), [Deepgram](https://deepgram.com/pricing). They change; check them before a large job.

## How a skill is built

| | For whom |
|---|---|
| `README.md` | people: what it is for, quick start, map of the files |
| `SKILL.md` | the agent, and people who want the whole route on one page |
| `references/` | details, one file per step or subject; read when needed |
| `scripts/` | tools; every one explains itself with `--help` |
| `assets/` | templates and examples to copy |
| `evals/` | example tasks with a description of a good result |

## Changing them

`python3 check_skills.py` checks the headers of the skills, the links and commands in the documents, the help of every tool and the example tasks. A new language needs one line in [shared/languages.json](shared/languages.json).
