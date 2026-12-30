# Step 2. The canonical text: one verified version of what is said

The canonical text is a list of cues in the source language: time, text, kind, and for each cue everything the individual sources say about it. Every target language is made from it. It lives in `cues.json`
(one cue per line, so changes read well in version control); `cues.py show` prints it for people.

## Which version wins

1. **A subtitle on screen in the spoken language.** It stays letter for letter, typos included; the meaning is what gets translated. Before calling something a typo, make sure it is not a name or a pun.
2. **The transcript**, where there is no subtitle. First listen to that stretch a second time.
3. **Times** come from the picture. A subtitle appears and disappears in a definite frame, while limits from speech recognition can be off by half a second.
4. **Somebody else's translation** never changes the source text. If it contradicts what you read, take it as a signal to look again.

If the text cannot be obtained in the spoken language at all (unknown language, damaged sound), subtitles in another language may serve as the base. Write that in the notes and tell the user the translation is indirect.

## Kinds of cues

| `kind` | What it is | Subtitles | Voice-over |
|---|---|---|---|
| `dialogue` | conversation, narrator, thoughts | yes | yes |
| `song` | lyrics | yes, at the side | no |
| `title` | title of the film, episode, chapter | yes | yes, briefly |
| `card` | narration card, document, message, notice to the viewer ("based on the novel by…", a warning) | yes, complete | the gist in one sentence; a notice not at all |
| `name` | caption with a person's name | yes | usually no |
| `sign` | sign, place, time, screen | yes | only if it matters to the scene |

The field `ad` marks advertisements (translated or left out, as the user prefers), `device` a voice from a phone, radio or loudspeaker.
**Not cues at all**: logos, watermarks, credits, licence and copyright screens (unless the user wants every card translated), badges such as "previously" and "next time".

## Gaps and differences

`cues.py gaps cues.json --against movie.asr.json` compares the text with the transcript and lists findings from the most important:

| What it shows | What it usually means | What to do |
|---|---|---|
| speech without a cue | a shout, a distant voice, a line the publisher left out, or invented text | second pass on the stretch; a real line can be copied under `# add`, times included |
| the same, but the transcript is doubtful there | mostly invented text | listen before adding anything |
| cue without speech | text on screen, a song, a thought, a whisper | look at the picture, correct the kind |
| different text | two subtitles glued together, a bad reading | look at pictures from the start and the end of the cue |

Small differences, such as one misheard name, are not listed. They stand in the sheets of step 4, where the transcript is next to every cue.

Chinese is compared by its sound, because a transcript writes 章伟 for 张伟 and mixes both scripts. That needs the small library `pypinyin` (`python3 -m pip install pypinyin`); without it the list is up to twice as long.

Compare with subtitles in another language too (`--against movie.en.ass`; then only the times count): a line there without a counterpart in your text is most often a subtitle that was not read.

**A second subtitle file**, for example a song at the side that was read from another region, comes in the same way: `cues.py gaps cues.json --against song.srt` prints its lines as rows for `# add`; change their kind to `song`. `cues.py show cues.json --start 20:00 --end 21:30` gives the numbers of the cues in a stretch, for corrections that concern all of them.

Write corrections to a file instead of editing `cues.json`. What was changed, and why, stays on record. `cues.py fix cues.json fixes.txt` applies them, all or none:

```
# text
41 | 三百万年前のことだ
# time
57 | 312.480 | 314.120
# add
355.2 | 356.0 | dialogue | 待って！
# delete
90 | a logo, not a line
# fields
12 | device=yes
30-34 | kind=song
```

Texts chosen from the picture have a file of the same sort, with a section `# screen` (its form is in `assets/agent-prompts/screen-text.md`). Give it to `cues.py create --screen screen.result.txt`, or later to `cues.py fix`.
`cues.py attach cues.json en=movie.en.ass` adds what another file says to every cue.

## Repeated material

Recaps, previews, opening titles and advertisements return in other episodes. Give their earlier translation as memory (`translation.py blocks --memory old.ja.srt:old.de.srt`):

- Songs, advertisements and texts from the picture that come back word for word take their translation over by themselves. That is why their kind, or `ad`, has to be right before the translation begins.
- Next to dialogue the translator sees the earlier translation. Keep to it unless the full context shows it was wrong.

## Before moving on

- `cues.py gaps` shows nothing you have not looked at.
- Numbers, dates and names are confirmed on the picture.
- Every cue has the right kind, and two people talking at once are two cues (the second with `position=8`).
- Once the speakers are known (step 4), `cues.py number` freezes the numbers. From then on the number of a cue is its number in every SRT file.

A cue that turns up after the translation: add it (`# add`), then `cues.py number cues.json --translation translation/` gives cues and translation their new numbers together. A voice-over made from these subtitles follows with `voice_over.py renumber`; its recordings stay valid.
