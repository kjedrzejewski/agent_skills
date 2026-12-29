# Languages: limits and pitfalls

Contents: [How much text fits](#how-much-text-fits) · [Timing rules](#timing-rules) · [Adding a language](#adding-a-language) · [Notes on languages](#notes-on-languages) · [What gets misread and misheard](#what-gets-misread-and-misheard)

## How much text fits

Characters per line and characters per second an adult viewer can read, as used by the tools ([languages.json](../../shared/languages.json)):

| Target language | Line | Reading speed |
|---|---|---|
| most languages in Latin, Cyrillic or Greek script; Hebrew, Persian | 42 | 17 |
| English, Arabic | 42 | 20 |
| Hindi, Bengali, Tamil, Telugu | 42 | 22 |
| Thai (tone marks and upper and lower vowels do not count) | 35 | 17 |
| Chinese | 16 | 9 |
| Korean | 16 | 12 |
| Japanese (horizontal text) | 13 | 4 |

The values follow the publicly available [Netflix Timed Text Style Guides](https://partnerhelp.netflixstudios.com/hc/en-us/sections/22463232153235-Timed-Text-Style-Guides); for Slovenian, Lithuanian, Latvian, Estonian, Persian and Cantonese, which have no guide of their own, the usual value of the closest group is used.
For children's programmes take about a quarter less. In Chinese, Japanese and Korean, Latin letters, digits, spaces and narrow punctuation count as half a character.

These are upper limits, not targets. A slower subtitle is a better subtitle.

## Timing rules

- Shortest time on screen: about 0.8 s (0.5 s in Japanese), longest: 7 s.
- Two lines at most; one line if it fits.
- Between two subtitles in a row: a gap of two frames, or at least half a second. Gaps in between flicker.
- A subtitle starts with the voice, within a frame or two. It may stay up to half a second after it, or up to a second when it needs the time to be read.
- Break lines after punctuation, before a conjunction or a preposition. Keep together: first name and surname, article and noun, a verb and its negation.

## Adding a language

Add one line to [languages.json](../../shared/languages.json); the field `about` in it explains the others. Needed: names, three-letter code, script, line length, reading speed, speaking rate, codes for Vision and PaddleOCR.
A new script also needs an entry under `scripts` with fonts that contain it. Words that should not end or begin a line are optional, but they improve line breaks noticeably.

## Notes on languages

### East Asian

**Chinese.** No tense, number or gender in the grammar: take them from the context. 他, 她 and 它 sound the same, so a transcript cannot tell "he" from "she". Surname first; people are often called by title or kinship. Large numbers count in ten thousands (万) and hundred millions (亿), a classic source of errors by a factor of ten. Set phrases are translated by meaning.

**Japanese.** The subject is usually left out and the verb comes last, so the meaning of an utterance appears only at its end: always translate the whole. Politeness shows who stands where. Decide once what happens to *-san*, *-sama*, *senpai*. Names in katakana are often foreign names; look for the original spelling. Small kana above a line (furigana) are read as a separate line.

**Korean.** Levels of speech and kinship words used as address (*oppa*, *hyung*, *eonni*) carry the relation between people; find a natural counterpart. Surname first.

As target languages these three have no spaces between words (Korean does), need full-width punctuation, and fit far fewer characters per line.

### Germanic and Romance

**English** as a source hides forms of address and the gender of a friend, doctor or colleague. Decide them for every pair of characters before translating. As a target it needs contractions to sound spoken.

**German**: *du* or *Sie* for each pair; long compounds make lines hard to break; the verb at the end limits how a sentence can be divided among cues. Texts run longer than in English.

**French**: *tu* or *vous*; a narrow space before `? ! : ;`; texts run longer than in English.

**Spanish and Portuguese**: agree on the variety first (Spain or Latin America, Portugal or Brazil), because pronouns and vocabulary differ. Spanish opens questions and exclamations with `¿` and `¡`.

**Italian, Dutch and the Scandinavian languages**: forms of address (*tu/Lei*, *je/u*); in Scandinavia the familiar form is normal, and a condensed style is expected.

### Slavic, Baltic and other European

**Polish, Czech, Slovak, Croatian, Slovenian, Serbian, Bulgarian, Russian, Ukrainian**: past tense and adjectives show the gender of the speaker or addressee; names decline, some languages have a vocative; polite and familiar address differ grammatically. Pronouns are dropped where the verb is enough. Unstressed small words (*se*, *się*, *же*) should not begin a line.

**Finnish, Estonian, Hungarian, Turkish**: long words with many endings, no grammatical gender. The third person does not say "he" or "she".

**Greek**: a question ends with `;`. **Lithuanian and Latvian** decline foreign names too.

### Right to left

**Arabic, Hebrew, Persian**: verbs and pronouns show the gender of the person addressed (not in Persian). Numbers and Latin names inside a line run left to right, so check mixed lines in a player. Speech is often in a dialect, while subtitles use the standard language, and transcripts of dialect are weak.

### South and Southeast Asian

**Hindi, Bengali, Tamil, Telugu**: vowel signs join with consonants; a font without proper shaping tears them apart. Several levels of "you".

**Thai**: no spaces between words, so lines may break only between phrases, where a space is written. Polite particles (*khrap*, *kha*) reveal the gender of the speaker.

**Vietnamese, Indonesian, Malay, Filipino**: "I" and "you" depend on age and relation, above all in Vietnamese. Vietnamese diacritics are easily lost in text recognition.

## What gets misread and misheard

| Script | Text recognition confuses | Speech recognition confuses |
|---|---|---|
| Latin | `l I 1`, `O 0`, `rn m`, missing accents | homophones, foreign names, word limits |
| Cyrillic | `з 3`, `о 0`, letters shared with Latin | unstressed vowels, names |
| Chinese | 己 已 巳, 未 末, 土 士, 日 曰, 天 夭, simplified and traditional forms | characters with the same sound, above all in names |
| Japanese | ー 一, ソ ン, シ ツ, ロ 口, カ 力 | kanji with the same reading, names |
| Korean | ㅐ ㅔ, 을 를 | ㅐ and ㅔ, names |
| Arabic, Hebrew | dots, similar final letters, stylised lettering | dialect, vowels that are not written |
| Thai, Indic scripts | marks above and below the line | word limits |

Everywhere: numbers, one-word subtitles and names deserve a second look, whatever the confidence reported by the program.
