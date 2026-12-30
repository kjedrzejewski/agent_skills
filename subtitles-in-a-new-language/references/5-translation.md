# Step 5. Translation

Contents: [Preparing the blocks](#preparing-the-blocks) · [How to translate](#how-to-translate) · [Text that fits the screen](#text-that-fits-the-screen) · [Special kinds](#special-kinds-of-cues) ·
[Several target languages](#several-target-languages) · [Review](#review) · [Errors worth hunting](#errors-worth-hunting)

## Preparing the blocks

```
translation.py blocks cues.json --targets de -o translation/ --size 120 --glossary glossary.md --notes notes.md
```

Each file `T01.md`, `T02.md`… holds about 120 cues grouped into utterances, with speaker, addressee and tone, hints from other sources, and a few cues of context before and after. The result goes to `T01.result.txt`:

```
# de
12 | Ich weiß es nicht.\nVielleicht morgen.
13 | Los!
# notes
13: shouted from a distance in the original
```

With `--memory old.ja.srt:old.de.srt` (the previous episode, or a pair of files with a song) returning material comes along. Songs, advertisements and texts from the picture with exactly the same words are done at once: their earlier translation goes to `finished.result.txt`, and the block marks them with `done`. For dialogue it is a hint.

One line per cue number, `\n` where a line break has to be exactly there; otherwise the tool breaks lines itself. Two languages may also be two files, `T01.de.result.txt` and `T01.en.result.txt`. `translation.py status translation/` shows missing numbers, rows that cannot be used, and the next step.

## How to translate

1. **Read the whole utterance first, then divide it among its cues.** One sentence often runs over two to five subtitles. In the target language it should still sound like one sentence with natural word order, even if the words land in different cues than in the original.
2. **Translate from the canonical text.** Subtitles in another language only confirm the meaning.
3. **Names and terms come from the glossary only**, including ranks and forms of address. If a term is missing, choose one, and report it in the notes so that it gets into the glossary.
4. **Dialogue has to live.** Colloquial where people talk casually, formal where the scene is formal. A joke or a pun is replaced by one that works in the target language, not explained.
5. **Forms follow the speakers table**: gender, number, first-name or formal terms. For a speaker marked `?` use neutral forms.
6. **Add nothing**: no translator's notes, no explanations in brackets, no tone labels.
7. **Numbers** stay exact. In dialogue, words usually read better than digits; on cards and in documents keep digits. Convert units only if the user asks.
8. **Swearing** keeps its strength; neither soften nor sharpen it.

If a voice-over is planned, punctuation guides the voice: no full stop where the sentence continues in the next cue, a full stop, question mark or exclamation mark where the utterance ends.

## Text that fits the screen

Two limits apply: characters per line (42 in most alphabets, 16 or fewer in Chinese, Korean and Japanese) and reading speed (characters per second). Both are in [languages.json](../../shared/languages.json); norms and exceptions are described in [languages.md](languages.md).

- When the text is too long, shorten the **meaning**, do not cut words mechanically: drop what the picture shows, fillers and repetitions; keep what the neighbouring lines refer to.
- Never shorten a term so that it means something else, and never drop a negation, a number, or who did what.
- `assemble` lets a long cue stay on screen up to a second longer, but only until the next text appears.
- Languages written with characters need far fewer of them. A line that is short in the source may be long in the target; that is normal, not an error.

## Special kinds of cues

| Kind | How |
|---|---|
| song | short and natural; no forced rhymes. Wordless singing (ah, la la) is left out. It is translated once and comes back by itself (`--memory`), so give it a second look: its mistakes come back, too |
| title | the established title if there is one; otherwise in the style of the work |
| card, document, message | complete, up to four lines; the heading in its own line, the rest without breaks: `assemble` makes the lines of a long card longer |
| name caption | name in the first line, function in the second |
| sign, screen | briefly; the thing, not every word on it |
| text that is already in the target language | copy it exactly, or leave it out if it is clearly legible |
| text in a third language | translate it like everything else, if the viewer is meant to understand it; leave it foreign if the characters do not understand it either |
| advertisement | normally, without comments; `assemble --ad-mark "de=[Werbung]"` puts a mark before it |

## Several target languages

Translate each language from the canonical text, one after another, so that an error in one does not spread to the next. Doing two languages for the same block at once is efficient, because the context is read only once: list both in `--targets` and write both sections of the result.
Do not translate the second language from the first. Do compare them: when they disagree in meaning, one of them is wrong.

## Review

```
translation.py review cues.json translation/          # R01.md: source, speaker and translations side by side
translation.py repeats cues.json --targets de         # the same sentence translated in different ways
translation.py assemble cues.json translation/ --base movie
```

The review is a second pair of eyes: a separate agent, or you with fresh attention. It returns **corrections only** (`R01.fixes.txt`, `number | full corrected text || reason`), in this order of importance: meaning, names, forms, punctuation, length. One review is enough; repeated reviews start changing style instead of errors.
Do not tell the reviewer which departures from the glossary to accept, unless the user has decided them. A name that `glossary.py check` reports and that stays as it is belongs in the final report, with the reason.

Then read the whole translation yourself, in order, like a viewer. Your own corrections go to `own.fixes.txt` and are applied last.

## Errors worth hunting

- the place, time or person of an action dropped while shortening,
- a term shortened so that it means something else,
- a reversed negation, a wrong number, swapped roles of who does what to whom,
- a sentence cut by a block border: each translator relied on the other and some words exist in neither block,
- a question answered in a different form than it was asked,
- the same phrase translated differently in two scenes that refer to each other,
- a recap or preview that differs from the scene it shows,
- polite and familiar forms mixed between the same two people.
