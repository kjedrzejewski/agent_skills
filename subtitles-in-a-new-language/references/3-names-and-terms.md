# Step 3. Names and terms: look them up first, invent them last

Viewers who know the book, the game or another release should hear the same names. So for every person, place, organisation and concept, find out how it is already translated and write the result down with its origin.

## Order of choice

For each target language separately (translations into different languages diverge, so do not infer one from another):

1. an **official translation** into that language: a published book, subtitles of a platform, a game, the publisher's site,
2. an **established fan equivalent**: a wiki, an encyclopaedia, reviews, well-known subtitles,
3. **through a culturally closer language** if the first two do not exist. For European languages that is usually English (official before fan-made), rendered freely in the style of the work rather than word for word,
4. through another related language,
5. **straight from the original** only at the end.

This concerns names and concepts. Sentences of dialogue are always translated from the canonical text.

**Exception**: an official translation widely agreed to be bad (many independent sources point at the same places). A single critic is not enough, because there is always one. Write down what you leave out and why.
A good official equivalent is neither improved nor shortened, even if it is long.

## Where to look

- Book editions: the list of characters, the table of contents and the free sample in a shop show official forms without buying the book.
- Fan wikis have language versions at `<wiki>.fandom.com/<language>/`. Check which exist and note it down, so nobody searches twice.
- Wikipedia: links to other languages on an article are the quickest dictionary of names.
- Episode titles and subtitles on platforms, game localisations, press articles (for real people and institutions).
- Sources in the original language, to learn who somebody is and where a name comes from.

Search with the original spelling **and** the title of the work. For rare terms a short query with the term in quotation marks works best.

## Your own equivalent

When nothing exists, create a name that sounds natural in the target language and fits the tone of the work. Keep its **length close to the original**: subtitles and voice-over have as much time for it as the film gives it. Of two good candidates take the shorter.
Check: `glossary.py length --glossary glossary.md --target de`. It leaves out entries whose origin or notes say "official".

Choose one system for writing foreign scripts and note which (pinyin for Chinese, Hepburn for Japanese, for Cyrillic the system usual in the target language). Decide the order of first name and surname once.

## The glossary

Plain Markdown tables (`assets/templates/glossary.md`). The first column is the original, then one column per target language, then origin and notes:

```
| ja | en | de | origin | notes |
|---|---|---|---|---|
| 暁 / あかつき | Akatsuki | Akatsuki | en: official; de: publisher's edition | a ship; feminine in German |
```

- The header names the languages by code or by name (`de`, `German`, `Deutsch`). Columns without a language hold the origin and notes.
- Variants in a cell are separated by ` / `. An abbreviation may stand in brackets.
- **Fit the sections to the work**: fantasy needs ranks of power and spells, a legal drama offices and titles, a documentary scientific terms. The core is always people, organisations, places and phrases that keep coming back.
- A section marked `<!-- always -->` goes to the translator whole (ranks, forms of address); `<!-- skip -->` never does (reading pitfalls, bibliography).
- Put grammar in the notes when it is not obvious: gender, declension, how the person is addressed.

`glossary.py extract` picks the entries that really occur in the material, so the glossary may be large while a translator gets only what is needed.

Record where names come from in `translation-sources.md` (template next to the glossary): which translation, by whom, official or fan-made, from which language, what you take from it.

## Several episodes

First read **all** episodes (steps 1 and 2), then survey the terms once, write the glossary, and only then translate. The same person may be captioned in one episode, called by a nickname in another and misheard by speech recognition in a third. Only the whole shows it.
The survey can be split among agents, two to four episodes each (`assets/agent-prompts/terms.md`).
