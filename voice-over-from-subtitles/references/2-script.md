# Step 2. The script: from subtitles to speech

Contents: [Format](#format) · [How to rewrite](#how-to-rewrite) · [What stays without a voice](#what-stays-without-a-voice) · [Tone](#tone) · [Writing for synthesis](#writing-for-synthesis) · [Scenes](#scenes) · [Checking the sense](#checking-the-sense) · [Lines added later](#lines-added-later)

## Format

```
== S05 Aya asks about the letter            a scene: one recording; name and short description
52-53 | Warum gerade ich?                   subtitle lines | text to be spoken
+54 | [worried] Ich kann doch gar nichts.   "+": the same person goes on, without a pause; [tone] where the mood changes
61@217.5 | Bitte … bleib.                   "@": its own time instead of the start of the subtitle
- 69 | a cry                                subtitle lines without a voice, with the reason
x 70 | Ihr gehört zu uns?                   stays in the recording of the scene, but not in the film (a misread sentence)
# comment
```

Every subtitle line must appear exactly once: spoken, or after `- `. `check` finds the missing ones.

Optional settings of a scene go in braces: `== S07 {voice=anna} the letter is read aloud`.

## How to rewrite

The viewer can have the complete translation in the subtitles, and the voice has less time than the eyes. So:

1. **Think in utterances, not in subtitles.** Join the sentences of one person into a natural stretch with connecting words. A subtitle is cut to fit the screen; read aloud, such pieces sound like a telegram.
2. **Spoken language.** Simple word order, verbs instead of nouns, forms people really say. Read it aloud, at least in your head.
3. **Length.** As a rule of thumb, the characters available are the seconds until the next person speaks × the speaking rate of the language (about 14 per second in most European languages, 4–5 in Chinese, 7 in Japanese). If silence follows, the voice may run into it.
4. **Shorten the meaning, not the words.** Drop what the picture shows, repetitions, fillers. Keep what the next line answers to, and every threat, joke, number and negation.
5. **Stay faithful.** Who did what, to whom, on what condition, and whether it is a question must survive the shortening.
6. **It works both ways.** If the spoken version turns out more natural or more exact than the subtitle, correct the subtitle too.

Example, 2.4 seconds until the next speaker:

| Subtitles | Voice |
|---|---|
| "I really have absolutely no idea where he could possibly have gone last night." | "I have no idea where he went last night." |

## What stays without a voice

Lines after `- `, with a reason:

- a name called out, a cry shorter than about 0.6 seconds, an echo of a word just said,
- songs, and notices to the viewer ("based on the novel by…", a warning),
- signs and screens under a conversation; captions of places already introduced,
- anything the original says clearly enough by itself ("No!", laughter).

Do not drop sentences that carry information. The voice does read, briefly: titles and chapters, narration cards, times and places that matter ("Twenty minutes earlier"), the first appearance of an important caption. Such a sentence should end before its text leaves the picture; `check` and `fit` name those that do not, if `new` was given `--cues`.

## Tone

`[calm]`, `[worried]`, `[angry]`, `[whispers]`… before the text, only for models that understand such tags. A tag lasts until the next one.

- A tag at each clear change of mood, the first one no earlier than at the second sentence of a scene (the reason is below). Rather mild than strong.
- No sounds: laughter, sighs and gasps come from the original.
- `whispers` only when the whole scene is whispered: it is much quieter than the rest.
- Dependable tags: *calm, gently, warmly, cheerful, amused, excited, curious, surprised, proud, solemn, relieved* · *worried, nervous, cautiously, sad, tired, weakly, bored, in pain, fearful, pleading, apologetic, desperate, frustrated* · *angry, urgent, determined, commanding, shouting, coldly, menacing, sarcastic, mockingly* · *whispers*. Any other word may do nothing or be read aloud, so `check` names it.
- Punctuation does half the work. "…" makes the voice hesitate, and the fitting stretches that pause to the actor's next words; so put it where the actor breaks off.

## Writing for synthesis

- Write numbers, dates and times in words, the way they are to be read. No symbols, quotation marks or brackets.
- Abbreviations: as they are read. If a letter-by-letter reading goes wrong, spell it out.
- A foreign name that is misread can get a phonetic spelling in the settings (`"pronunciation"`), without touching the subtitles. First try the normal spelling: good models often know it.
- **The first words of a scene** are the riskiest, and so is the word straight after a tone tag: it may be read with a foreign accent or lose its first sound. So begin a scene without a tag, with a word that cannot be mistaken for a foreign one. `check` names scenes that begin with a tag.
- The same goes for words spelled as in English that mean something else in the target language.

## Scenes

- 400–1400 characters, cut where the film itself pauses or changes place. Never in the middle of an exchange.
- Too short scenes lose the flow, too long ones are expensive to repeat for one error.
- An advertisement or another insert is a scene of its own, so a repeated one can use the same recording again. If the voice-overs of the other films are known (`new --earlier "episodes/*/voice"`), the draft takes over such a scene as it is, says so in its heading, and leaves nothing to record. Do not change a word in it.

## Checking the sense

`voice_over.py compare movie.voice` writes `comparison.md`: for every sentence the original, the full subtitles and what the voice says, with the room it has, and between them the lines without a voice. It needs `cues.json` for the original; add it with `--cues` if `new` did not get it.

Somebody other than the author reads it, because the author reads what was meant. Shortened sentences are where the sense changes most often. The answer, `script.fixes.txt`, has a row only for sentences that have to change:

```
52-53 | [worried] Why does it have to be me? || it was a statement
```

`voice_over.py correct movie.voice movie.voice/script.fixes.txt` puts all of them into the script, or none if a row fits no sentence, and says which recorded scenes would have to be recorded again.

## Lines added later

The script refers to subtitles by number. When lines are added to the subtitles or taken out of them, every step stops and says so, because all sentences after that place would land at a wrong time. `voice_over.py renumber movie.voice` finds the lines again by time and text, changes the numbers, and lists the new lines, which still need a sentence or a reason. The text of the scenes stays the same, so no recording is lost.

It compares the subtitles with `script.srt`, a copy from the time when the script was written. For a folder without that copy give the old subtitles: `--before old.srt`.
