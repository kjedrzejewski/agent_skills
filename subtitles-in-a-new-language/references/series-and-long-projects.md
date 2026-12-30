# Series and long projects

What changes when there are ten episodes instead of one film: the work is interrupted and resumed, names have to match across hours of material, and knowledge from one episode is needed in another.

## Order of work

1. **All sources of all episodes first** (steps 1 and 2), up to the canonical text of each.
2. **One survey of terms** through the whole, then the glossary and the notes on the world and the plot (step 3).
3. **Speakers** episode by episode, with one list of characters (step 4).
4. **Translation** episode by episode, in order.
5. **Consistency** at the end: repeated sentences, titles, songs, forms of address.

Translating episode by episode from the start seems faster, but names then change in the third episode and the first two have to be corrected.

## Folder layout

```
project/
├── glossary.md               names and terms, the only place where they are decided
├── translation-sources.md    where the names come from
├── world.md                  facts about the world: how things work, who belongs where
├── plot.md                   a summary per episode, with "as of episode N" at the top
├── style.json                colours of the characters, sizes, bars
├── fixed-texts/              songs, opening titles, advertisements: a pair of files each, opening.ja.srt and opening.de.srt
└── episodes/
    └── 03/
        ├── source.txt        path of the video (the video itself stays where it is)
        ├── raw/              what was read: SRT, transcripts, lists of screen text
        ├── cues.json         the canonical text
        ├── notes.md          characters, relations and settled doubts of this episode
        ├── speakers/         sheets and results
        ├── translation/      blocks, results, corrections
        └── movie.ja.checked.srt, movie.de.srt, movie.de.ass
```

If several works share one world (a series and its film, a book and its adaptations), keep the common names and facts in one place above the projects, and in each project only what belongs to it alone. `glossary.py extract` accepts several glossaries; the first one wins.

## What to keep

Keep under version control everything that cost thought and cannot be recreated with one command: canonical texts, tables of speakers, translations, corrections, the glossary. Leave out what is heavy or easy to recreate: video, sound, pictures, sheets, caches, logs.

Do not copy the video into the project. Tools read it from its own place.

## Resuming

- Every step writes its result only when it is complete, so an existing file means a finished step.
- Repeating the same command continues interrupted reading or transcription.
- `translation.py status` shows the state of a translation and the next step.
- For a longer project keep a table: episode × step. It is the first thing to look at after a break.

## Moving knowledge between episodes

- The recap of an episode repeats the previous one, and the preview shows the next. Give both to `translation.py blocks` as `--memory`.
- Songs, opening titles and returning advertisements are translated once; with `--memory` their translation is taken over without a translator. What does not stand in the previous episode comes from `fixed-texts/`: `--memory 02/movie.ja.checked.srt:02/movie.de.srt fixed-texts/opening.ja.srt:fixed-texts/opening.de.srt`.
- A scene with the same subtitles needs no second recording of a voice-over either: `voice_over.py new … --earlier "episodes/*/voice"`.
- After each episode add new names to the glossary, new facts to `world.md` and a summary to `plot.md`. Skipped once, these files are out of date for good.
- Write down what must not be revealed too early, for example that two characters are the same person. The translator of an early episode has to know it in order not to give it away.

## Using agents sensibly

- Six to eight agents at once at most. More of them lose more work when a limit ends in the middle.
- One check of each kind. A second review of the same thing finds little and costs as much as the first.
- Prepare the material (tables, sheets, excerpts) before handing it out. An agent that has to look for it itself costs several times more.
- Verify what agents report about the picture. A confident description of a text that is not there does happen.
