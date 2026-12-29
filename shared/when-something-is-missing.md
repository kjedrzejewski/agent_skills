# When something is missing

The tools support exactly one solution for each job: ElevenLabs for the voice, openai-whisper for speech, Vision (macOS) or PaddleOCR for text in the picture, VLC for previews, ffmpeg for everything about video files. If one of them is not available, or the user prefers something else, **bridging the gap is the agent's job**. The tools work with plain files, so any other solution fits in as long as it delivers the same file.

A missing part is no reason to stop, and no excuse for quietly switching to something worse. The user decides; the agent finds out what there is to decide about.

```mermaid
flowchart LR
    missing(["something<br/>is missing"]) --> look["look for<br/>another way"]
    look --> trial["try it on<br/>a short sample"]
    trial --> offer["offer<br/>the options"]
    offer --> choice(["the user<br/>decides"])
```

## In five steps

1. **Find out what exactly is missing.** `check_setup.py` names the component and says what it is needed for.
2. **Look around for another way** that is already here: other programs on the computer, services that are set up (names of variables with keys, never their values; command line programs that are signed in), connectors among your own tools, and what you can do yourself, such as reading text from a picture.
3. **Try it on a short, hard sample** of this material and judge it for this language and this purpose. "It runs" is not "it is good enough".
4. **Offer the options**, the recommended one first. For each, one line: what it is, the quality to expect, the cost, what leaves the computer, and what the user has to do.
5. **Go on with everything that does not depend on it.** Note the choice in the settings or notes, and mention in the final report what was used instead and what difference it makes.

**Ask before** using a service that costs money or receives the user's material, installing a program, downloading a large model, or delivering lower quality than the user expects. A service that happens to be set up is not yet a service the user wants to use for this.

## How to put it to the user

> There is no ElevenLabs key here, so I cannot record the voice yet. These are the options:
>
> 1. **Add the key** (recommended): put it in the variable `ELEVENLABS_API_KEY` and tell me when it is there. For this film about 12,000 characters.
> 2. **The speech service you already use here** (NAME): it speaks the language well; in the emotional scene of my trial it sounded flatter. It is paid through your account, and the text of the script would be sent there.
> 3. **The voice built into the system**: free and offline, but it sounds mechanical. I would use it only to try out the timing.
> 4. **Script now, voice later**: I prepare everything up to the recording.
>
> Which one shall I take? Meanwhile I am finishing the script.

Name only options that were really found, and prices only if they are known.

## What a replacement has to deliver

| Job | The tools use | Another solution has to deliver | Good enough if |
|---|---|---|---|
| voice | ElevenLabs | for every scene a sound file in `recordings/`, under the name that `voice_over.py status` shows. The times of the words come with it as a JSON file, or openai-whisper finds them. [Step by step](../voice-over-from-subtitles/references/3-recording-and-listening.md#a-recording-made-elsewhere) | a listener would follow a whole film with it: right accent, no misread words, no monotony in a 20-second sample |
| speech to text | openai-whisper | an SRT file with the times of the sentences | in two minutes with known text, 9 of 10 words and the names of people are right |
| text from the picture | Vision or PaddleOCR | an SRT file with the subtitles; for signs a table `from \| to \| kind \| place \| text` | 10 subtitles in a row are read without a mistake, accents and similar characters included |
| preview | VLC | nothing: look at the same moments in another player | the real fonts and positions can be seen |

## When there is no replacement

| Missing | What still works | What the user should know |
|---|---|---|
| speech to text | subtitles from the picture or the file as the only source | nothing confirms them; uncertain places have to be listened to by a person |
| text from the picture | the transcript as the only source; for short clips, reading contact sheets yourself | names may be misspelled |
| voice | subtitles, script, timing | the recording can follow later without changing anything |
| memory or a graphics card | a smaller speech model, one step at a time | how much longer it takes, or how many more mistakes to expect |
| web search | the user's own glossaries and books; your own knowledge, marked as unverified | which names are guesses, as a list to approve |
| disk space | another disk (`--work`), work in parts | only the user decides what may be deleted |
| a file that can be opened | another copy or release | copy protection is not something to work around |

## Keys

- Best: a variable of the system or of the session. Also fine: a file outside the project, readable only by the user, named in `ELEVENLABS_API_KEY_FILE`.
- Never in the chat, in a command, in a script, in a settings file or in a repository. If a key was pasted into the chat anyway, do not repeat it, and advise replacing it afterwards.
- A key needs only the permission for this job, and a spending limit if the service offers one.
