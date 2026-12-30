# Step 1. The voice

## Choosing a voice

- **Try it on the hardest scene**, not on a neutral sentence: fast dialogue, shouting, foreign names. A voice that is beautiful in calm narration may break down there.
- Compare two or three voices on the same scene of 15–30 seconds, at the same loudness, mixed with the original sound.
- For a voice-over choose a voice that stays in the background: even, clear, not acting more than the actors do.
- Check that the voice speaks the target language without a foreign accent. Not every voice sounds equally good in every language.
- One voice for a whole film and for a whole series. Changing it is more distracting than any imperfection.
- Use only voices you have the right to use. Cloning a real person's voice needs that person's consent.

## ElevenLabs

The tools record with [ElevenLabs](https://elevenlabs.io). Together with the sound it returns the time of every character, which makes it possible to put each sentence in its place.

- **Key**: in the variable `ELEVENLABS_API_KEY`, or in a file named in `ELEVENLABS_API_KEY_FILE`. The permission for text to speech is enough. Never write the key into a command, a script or a settings file.
- **Voice**: its identifier (`--voice`) is shown in the voice library of the service.
- **Model**: the newest models follow tone tags in square brackets and use only two voice settings, *stability* and *similarity*. A higher stability keeps a long scene even.
- **Price**: every character counts, also tags, spaces and pauses. The answer to each request states its real cost, and the tool adds the costs up.
- **Requests at the same time**: the number depends on the plan. More than that is refused and repeated later, so `"parallel"` in the settings should match the plan.
- A voice from the public library can be withdrawn by its owner, and some have a stricter content filter. For a long series choose one that is guaranteed to stay.

Models, limits and prices change. Check the current pages of the service before a large job.

Another voice service or a recording by a person can take its place; [when something is missing](../../shared/when-something-is-missing.md) says which files have to be delivered.

## Cost

`check` counts the characters, and only for scenes without a recording. A script written for speaking is shorter than the full subtitles, so estimate from the script, not from the SRT file.
State the number of characters and the price before a large recording, and also the size of the first trial.

Recordings are stored under a name computed from the text, the voice, the model and the settings. The same scene is therefore taken from the disk every time, also when the work is interrupted, and also from the voice-over of another film: from folders next to this one and from those named with `new --earlier`, or in the setting `"earlier"`. **Do not delete the `recordings/` folder** while corrections are still possible.

## When a text is refused

Moderation may block a violent or otherwise sensitive scene. Do not split or reword the scene to slip past the filter. Tell the user, and let them decide: another voice, a scene without a voice, or a different text they are comfortable with.
