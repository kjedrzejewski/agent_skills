# Step 3. Recording and listening

## Recording

```
voice_over.py check movie.voice                   characters, cost, expected delays
voice_over.py record movie.voice --only S05 --yes a trial
voice_over.py record movie.voice --yes            all missing scenes
```

- Record a trial of one or two scenes, take it through `fit` and `mix`, and let the user hear it before the rest is recorded.
- Recordings are saved one by one, so an interruption loses nothing.
- The number of requests at the same time depends on the plan (`"parallel"` in the settings). More does not help, it only causes refusals.

## Listening

```
voice_over.py listen movie.voice
```

Speech recognition listens to every recording and shows words that differ from the script. Not every difference is an error of the voice:

| Difference | Usually |
|---|---|
| a number written as digits, a different spelling of a name | false alarm |
| a word that sounds the same | false alarm |
| the first word of a scene changed or missing | real: a foreign accent or a lost first sound |
| a word from the previous sentence repeated | real |
| a word replaced by a similar one in the middle | listen to it; both happen |

The tool lets speech recognition hear every doubtful sentence a second time on its own, also when the first pass has lost half a minute at once. What was right then is only listed briefly; what stays different both times is worth your attention. If you cannot listen yourself, judge by the pronunciation in that language: a name spelled another way but spoken the same is right, another word is not. Name the places that stay doubtful, with their times, in the final report.

`listen movie.voice --accept 12,30-31` notes that these sentences are right after all, so nobody has to judge them again.

Without a speech recognition program, the user or you have to listen to the recordings. Do not skip it: a misread name in the first scene is heard by everybody.

## A recording made elsewhere

Another service, another program or a person can do the recording. The tools only need the sound:

1. Make a trial in a folder of its own, so that nobody takes it for the finished recording: `cp -R movie.voice trial.voice`.
2. `voice_over.py status trial.voice` prints a name for every missing scene, such as `6b671d00a7d9  S01`.
3. Record the whole scene in one go, with a short pause where the script changes the speaker, and save it as `trial.voice/recordings/6b671d00a7d9.wav` (or .mp3, .flac, .m4a, .ogg, .opus, .aiff). Tone tags are not read aloud.
4. If the service gives the time of every word, put it next to the sound as `6b671d00a7d9.json`: `{"words": [["Good", 0.0, 0.31], ["evening.", 0.35, 0.9]]}`. Without it `voice_over.py listen` finds the times, which requires openai-whisper.
5. Then `fit`, `mix` and `embed` as usual.

The name belongs to this text, this voice and these settings. After a change in the scene `status` shows a new one.

## Repairing cheaply

Changing one sentence means recording the whole scene again. Often there is a cheaper way:

1. Mark the bad sentence with `x` at the start of its row. It stays in the recording but does not enter the film. The text of the scene does not change, so nothing is recorded or paid.
2. If the sentence is needed, write it again, worded differently, in a short scene right after this one, with the same line numbers. **Begin the short scene with a neighbouring sentence, muted as well**: it takes the risk of the first words and sets the tone.

```
== S08 the station
x 81 | Jetzt gehen wir los.
82-83 | Der Zug wartet nicht.
== S08a the station, repaired
x 82-83 | Der Zug wartet nicht.
81 | Also los, gehen wir!
```

A short scene costs a few dozen characters instead of several hundred. Rewording works better than recording the same text again: a voice tends to repeat its mistake.

In a short scene a shout often comes out louder than in the long one. `fit` names repaired sentences that differ in loudness from those around them; if one sticks out, record it with a milder tag.
