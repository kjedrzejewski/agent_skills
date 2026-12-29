# Step 7. The final check

## What the tools check

```
check_subtitles.py movie.de.srt --lang de --source movie.ja.checked.srt --cues cues.json --video movie.mkv
glossary.py check --source movie.ja.checked.srt --translation movie.de.srt --glossary glossary.md
translation.py repeats cues.json --targets de
```

| Finding | What to do |
|---|---|
| different number of cues, different times | assemble again; never correct times in one language only |
| empty cue, cue identical to the source | a missing translation, or a name that really stays the same |
| remains of a foreign script | an untranslated word; a proper name written in the original on purpose is fine |
| too fast to read, line too long | shorten the meaning (step 5) |
| the same translation twice, or translations moved by one place | a slip while filling in the table; compare with the source from that cue on |
| far shorter or longer than the source | a part is missing, or it stands in a neighbouring cue |
| very short cue | join it with its neighbour if it is the same person |
| overlapping cues | fine for two speakers at once; otherwise an error in the times |
| different digits than in the source | check on the picture; most often a real mistake |
| a term without its equivalent | a different form of the word, or a name translated freely; decide and correct |

The report shows ten places of each kind; `--all` shows every one. Errors must reach zero. Warnings are to be read one by one: some of them are deliberate choices.

## What only eyes can check

- a dozen or more pictures with subtitles as the player shows them: the first cue, the densest dialogue, two people at once, every kind of on-screen text, a song, the last cue,
- whether subtitles start with the voice: listen at the beginning, in the middle and at the end (a drift shows only at the end),
- every language track and both versions, in the player the user has.

## Reading aloud

Read the translation from beginning to end as if you saw the film without the original. Stop wherever something does not follow from what came before. Most often that is a real mistake: a wrong speaker, a lost negation, a sentence cut in the wrong place.

## Handing over

Tell the user, briefly:

1. which files there are and what each is for,
2. what you assumed without asking (languages, forms of address, songs, advertisements),
3. uncertain places with their times, and what could not be read or heard,
4. what was not checked, if anything.

Good follow-ups to offer: a voice-over (`voice-over-from-subtitles`), or putting the subtitles into the film file (`working-with-video-files`).
