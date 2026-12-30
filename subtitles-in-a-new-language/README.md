# Subtitles in a new language

Turns a film, a series, a lecture or any other recording into subtitles in the languages you choose. It uses everything the material offers: subtitles burned into the picture, soft subtitles in other languages, speech, text on screen, other releases, glossaries and the web.

**You get**: `movie.de.srt` (plays everywhere), `movie.de.ass` (with colours, positions and translated signs), and the verified source text `movie.ja.checked.srt`.

## How it works

```mermaid
flowchart LR
    picture["picture"] --> source["verified<br/>source text"]
    sound["sound"] --> source
    files["other<br/>subtitles"] --> source
    source --> names["names,<br/>speakers, tone"]
    names --> translation["translation"]
    translation --> result(["styled and<br/>checked"])
```

The source text is verified first, because an error there cannot be seen in the translation any more. Every step leaves a file you can open, correct and run again.

## Quick start

With Claude: "Make German subtitles for movie.mkv". Claude follows [SKILL.md](SKILL.md) and asks only what the files cannot tell.

By hand, from the folder of the skill:

```
python3 scripts/check_setup.py --source ja --target de    what is installed, what is missing
python3 scripts/inspect_source.py movie.mkv               what the film offers, and which commands come next
python3 scripts/self_test.py                              a one-minute trial on a generated clip
```

## What it needs

`check_setup.py` says what is missing and how to install it on this system (macOS, Linux, Windows).

| | |
|---|---|
| **Programs** | Python 3.10+, ffmpeg 5.1+, `numpy`, `pillow` |
| **For text in the picture** | Vision (built into macOS, needs the free Command Line Tools) or PaddleOCR |
| **For speech** | openai-whisper |
| **For previews** | VLC |
| **Useful for Chinese** | `pypinyin`, a small Python library: compares subtitles and speech by their sound |
| **Memory** | 24 GB is comfortable, 16 GB is enough if little else is running. The default speech model, Whisper `large-v3`, takes up to 12 GB; `--model turbo` 6 GB, `medium` 5 GB, `small` 2 GB. PaddleOCR takes 1 to 2 GB per process for subtitles and up to 6 GB for whole pictures |
| **Computing power** | 4 processor cores are enough, 8 are comfortable; a graphics card is not required. One hour of film with the default speech model: about 11 minutes on a middle-class NVIDIA card, 10 to 60 minutes on Apple chips, and over three hours on a processor alone. `--model turbo` is several times faster and nearly as accurate |
| **Disk** | 3.1 GB for the default speech model, 0.2 GB for PaddleOCR, both downloaded at first use; up to about 1 GB of work files per film |
| **Outside services** | none required. The models of Whisper and PaddleOCR are downloaded once, free and without an account. Looking up established names needs web search |

**Cost**: about $50 worth of work of the language model for one hour of film, or nothing extra with a subscription; the [overview](../README.md#the-tested-setup) shows the steps and cheaper ways.

Without subtitles in the picture no text reader is needed. Without a speech recogniser the result is checked against one source less. For other solutions see [when something is missing](../shared/when-something-is-missing.md).

## What is where

| | |
|---|---|
| [SKILL.md](SKILL.md) | the whole route on one page |
| **references/** | **details, one file per step** |
| [1-sources.md](references/1-sources.md) | what can be read from the material, and how far to trust it |
| [2-canonical-text.md](references/2-canonical-text.md) | one verified version of what is said |
| [3-names-and-terms.md](references/3-names-and-terms.md) | looking up established names, keeping a glossary |
| [4-speakers-and-tone.md](references/4-speakers-and-tone.md) | who speaks, to whom, and how |
| [5-translation.md](references/5-translation.md) | translating, reviewing, typical errors |
| [6-styling.md](references/6-styling.md) | positions, colours, fonts, formats |
| [7-final-check.md](references/7-final-check.md) | what to check and what to hand over |
| [languages.md](references/languages.md) | limits and pitfalls by language, adding a language |
| [series-and-long-projects.md](references/series-and-long-projects.md) | many episodes, shared worlds, resuming |
| **assets/** | **files to copy** |
| [templates/](assets/templates) | glossary, notes, record of translation sources |
| [agent-prompts/](assets/agent-prompts) | ready instructions for helper agents |
| [style.json](assets/style.json) | default look of styled subtitles |
| **scripts/** | **tools; each explains itself with `--help`** |
| `check_setup.py`, `self_test.py` | is everything installed, and does it really work here |
| `inspect_source.py` | tracks, subtitles, zones of text, suggested route |
| `read_burned_subtitles.py`, `read_screen_text.py`, `ocr.py` | text from the picture |
| `transcribe.py` | text from speech |
| `subtitle_files.py` | extract, convert, shift, compare subtitle files |
| `cues.py` | the canonical text: gaps, corrections, speakers |
| `glossary.py` | excerpts for translators, checking names |
| `translation.py` | blocks, status, review, assembling |
| `style.py` | SRT to styled ASS |
| `check_subtitles.py` | the final check |
| `common/` | finds [shared](../shared), the code used by all three skills |
| **evals/** | example tasks with a description of a good result |

## Related skills

`voice-over-from-subtitles` records a voice that reads the subtitles. `working-with-video-files` puts subtitles into the film, cuts, joins and compares files.
