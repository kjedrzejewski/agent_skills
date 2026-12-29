# Task: survey of names and terms

Fill in the capitalised parts. Give the agent the canonical texts of two to four episodes (SRT files, or the output of `cues.py show`) and the present glossary.

---

Read the files: FILES (canonical text: number, time, text) and GLOSSARY. Then write one file: RESULT. Two steps only: read everything at once, write once. No other tools.

Find what has to sound the same everywhere, and is missing from the glossary or wrong in it:

1. **Proper names**: people (also from captions, documents, phone calls), nicknames and forms of address, places, vehicles, organisations, titles.
2. **Terms**: only those that occur at least twice, matter to the plot, or could easily be translated in two ways.
3. **Repeated sentences**, catchphrases, quotations, above all if they return in another episode.
4. **Errors in the glossary**: wrong spelling, gender or function, two entries for one thing.
5. **Suspicious source text**: a sentence without sense that is probably a reading error. Say what it should be and why. Deliberate puns stay.

Leave out ordinary words, interface labels, lyrics, and entries the glossary already has right. Few and certain rather than many just in case.

Result:

```
# new
original | what it is | where (episode #number, …) | suggestion in TARGET LANGUAGE | look up on the web? yes/no
# phrases
original | who says it, what it refers to | where | suggestion
# glossary
entry | what is wrong and how it should be | where
# text
where | is | should be | why
```

Suggestions: natural in the target language and about as long as the original.
