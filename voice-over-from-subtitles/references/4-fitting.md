# Step 4. Fitting the recording to the original

`voice_over.py fit` cuts each recording between sentences, at the quietest point, and puts every sentence back in its place. The picture is never slowed down or changed.

## What happens to a sentence that is too long

In this order; each next step is used only if the one before is not enough:

1. it starts about a third of a second after the actor and **runs into the silence after the line**,
2. it **starts earlier**, in the silence before the line: at most one second, and only if enough silence is left to separate it from the previous utterance,
3. **pauses inside** the sentences get shorter,
4. the whole run of sentences gets **slightly faster**, evenly, by 15% at most,
5. what still does not fit is reported as too late: **the text has to be shortened**.

The other way round, when an actor falls silent in the middle of an utterance, the pause of the voice is stretched to the actor's next words. After "…", a full stop or a question mark it may grow a lot, after a comma a little, and where there is no punctuation not at all, because that would tear the sentence apart.

## Settings

In `voice_over.json`, section `"fitting"`. The defaults suit most films.

| Setting | Meaning | Default |
|---|---|---|
| `lag` | how long after the actor the voice enters | 0.35 s |
| `gap` | shortest pause between two sentences of the voice | 0.15 s |
| `late` | delay that is still accepted without any action | 0.8 s |
| `tempo` | highest acceleration | 1.15 |
| `early` | how much earlier than the actor a long sentence may start | 1.0 s |
| `apart` | silence needed before a sentence that starts early | 0.7 s |

For a lecture or an interview, where one person talks for minutes, a larger `lag` (0.8–1.5 s) sounds natural. For quick comedy a smaller one.

## Reading the report

- **Median delay** of 0.3–0.5 s is ideal. Up to about one second nobody notices.
- **Too late**: the report says by about how many characters the text is too long. Shorten that sentence or, more often, the ones before it, because the delay usually builds up earlier.
- **Many sentences accelerated**: the script as a whole is too long. Go back to step 2 instead of raising `tempo`.
- **Overlaps** must be zero.

Correcting the script changes the recording of its scene. So first go through all the warnings, correct everything at once, and only then record again.

`check` prints the same report before anything is recorded, from the average pace of the language. For scenes that are recorded already it uses their real length, but only `fit` knows the pauses inside them, so its report is the one that counts.

## Results

- `plan.json`: for every sentence its place on the time line, its tempo and its delay.
- `words.json`: the time of every spoken word in the film. It remains useful after the recordings are deleted: for searching, for word-by-word subtitles, for repairs. `voice_over.py words movie.voice --start 4:48 --end 5:12` prints a passage.
