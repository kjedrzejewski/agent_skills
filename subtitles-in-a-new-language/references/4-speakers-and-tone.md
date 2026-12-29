# Step 4. Speakers and tone: who, to whom, and how

Why settle this when the words are already known:

- **grammatical forms**: in many languages verbs, participles or adjectives depend on the gender of the speaker or the person addressed (Spanish *cansado/cansada*, Czech *řekl/řekla*, Hebrew almost everywhere),
- **forms of address**: *tu/vous*, *du/Sie*, *tú/usted*, levels of politeness in Japanese and Korean,
- **colours** of subtitles, and telling two people apart who talk at once,
- **the voice-over**, which needs the mood of the scene.

If no target language needs it (English, for example) and there will be neither voice-over nor colours, settle speakers only where the text is ambiguous.

## How to know who speaks

From the strongest evidence:

1. **Words in the dialogue**: a name used in address, "son", "doctor", pronouns. Search the whole text before believing the pictures.
2. **The picture**: whose mouth is open, whom the others look at. Beware of shots that show the listener.
3. **Pitch of the voice** (`cues.py pitch`): men mostly 85–165 Hz, women and children mostly 165–300 Hz. Shouting raises it, music distorts it, and adults who speak for children mislead. Pitch alone settles nothing.

One actor may play several characters, especially in animation. Do not merge people because they sound alike.

What cannot be settled stays `?`, and the translator uses neutral forms. That is better than guessing.

## How to do it

```
cues.py pitch cues.json
cues.py sheets cues.json -o speakers/ --size 100
cues.py speakers cues.json speakers/*.result.txt
```

For one hour of film `pitch` takes about a minute and `sheets` one to three; with a 4K film `sheets` needs up to 3 GB of memory.

`sheets` makes blocks: a table `S01.md` (cue, what the transcript hears, pitch) and contact sheets `S01_1.jpg` with cue numbers. Go through them yourself or give them to agents (`assets/agent-prompts/speakers.md`). A result looks like this:

```
# speakers
12 | Kenji | m | Aya (f) | worried | whispering, on the phone
# text
15 | corrected text, if the picture shows something else
```

The fields are: cue or range (`13-15`), speaker, gender, to whom, tone, note. Those at the end may be left out. `speakers` then lists everybody with gender and usual pitch, points out a person with two genders, and shows which cues still have no speaker.

Write the tone as an English word that voice models understand: `calm`, `worried`, `angry`, `amused`, `sad`, `urgent`, `whispers`… Leave it empty for plain information.

The speaker `narrator` is a narrator, `?` somebody who cannot be recognised. To whom: a name, `everyone`, `self` for thoughts; empty for a narrator or a cry at nobody.

## Put the findings into the notes

Every translator receives `notes.md` (template in `assets/templates/`). Its most valuable parts: the list of characters with gender and relations, who is on first-name terms with whom, settled doubts with cue numbers, and what must not be given away too early (that two characters are one person, for instance).
