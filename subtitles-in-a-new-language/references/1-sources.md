# Step 1. Sources: what the material offers and how to read it

Contents: [Where to begin](#where-to-begin) · [Whom to trust](#whom-to-trust) · [Subtitles in the file](#subtitles-in-the-file) · [Burned-in subtitles](#burned-in-subtitles) ·
[Speech](#speech) · [Text on screen](#text-on-screen) · [Other releases](#subtitles-from-another-release) · [Time, memory, disk](#time-memory-and-disk)

## Where to begin

`inspect_source.py movie.mkv` lists audio and subtitle tracks, chapters, files lying next to the film, black bars, and the zones where text keeps appearing. At the end it suggests commands. If it could not guess the language, run it again with `--lang`: the commands depend on it.

Before a long run, **try one or two minutes** (`--start 5:00 --end 7:00`) and compare the result with the picture. A wrong region or language shows at once instead of after an hour.

## Whom to trust

| Source | Strong side | Typical errors |
|---|---|---|
| soft subtitles in the spoken language | ready, clean text | shifted times, missing shouts and signs, shortened lines |
| burned-in subtitles | true spelling of names, exact times | characters that look alike, lost one-word subtitles |
| speech recognition | speech without a subtitle, sentence limits | similar sounds in names, invented sentences in silence and music |
| subtitles in another language | meaning, timing, captions for text on screen | somebody else's mistakes, translator's additions, different names |
| machine-made subtitles | a rough idea of the plot | a bit of everything |

So take spelling and times from the picture, missing lines from the sound, and treat other people's translations as a hint, never as the source.

## Subtitles in the file

```
subtitle_files.py extract movie.mkv                          # the tracks: language, number of subtitles, an example
subtitle_files.py extract movie.mkv --track 0:s:1            # one text track, here into movie.en.ass
subtitle_files.py offset movie.ja.srt --against movie.mkv    # is it in time?
```

A track comes out in its own format (`.srt`, `.ass` or `.vtt`); `convert` changes it.

- **Always measure the offset** before building on them. Web releases can be off by several seconds, and subtitles made for 25 frames per second drift against a 23.976 version. `offset` compares with the sound of the film or with any other subtitles, in any language, and prints the `shift` command that repairs the times.
- Episodes of one series share their songs, and subtitles of the wrong episode can match there. A shift of minutes or a changed speed that nobody expected is a reason to look at a few lines yourself.
- ASS files often keep dialogue, signs and songs in separate styles: a ready hint about what is what.
- Text in brackets, especially at the top, is usually a caption for text in the picture. Two lines with dashes are two people talking at once.
- Official subtitles have gaps and typos too. Compare them with the speech (step 2).
- **Bitmap subtitles** (PGS from Blu-ray, VobSub from DVD) are pictures. `extract --track 0:s:2 --on-black movie.pictures.mkv` draws them on black with their original times and prints the command that reads them (`read_burned_subtitles.py --mode bar`).
- Old files that are not in UTF-8 need `--encoding`, for example `cp1250`, `cp1251` or `gb18030`.

## Burned-in subtitles

```
read_burned_subtitles.py movie.mkv --region 10%:82%:80%:14% --lang ja -o movie.ja.srt
```

**Region.** Take it from the inspection. When measuring by hand, look at pictures that do have a subtitle (a bright scene without one misleads) and leave room for a second line. Keep logos and clocks in the corners outside.

**Mode** is found automatically; `--mode` overrides it. `bar`: the text lies on plain black. `picture`: it lies on the film itself. In both the limits are exact to the frame; only the edges of a slow fade are uncertain by a few frames.

**Doubtful places** are listed in `movie.ja.doubtful.md` with contact sheets next to it, usually a few percent of all subtitles. Look at the sheets, write corrections to `movie.ja.fixes.txt` (`number | correct text`) and run the same command with `--apply-fixes`. The numbers are those of the doubtful list, not of the SRT; without a text after the bar the subtitle is deleted.
An entry without a text means letters that no reader recognised. Look at its picture: write the text if there is one; if it is only a pattern of the film, leave the entry alone.

**Pale letters**, grey or half-transparent as in flashbacks, are found with `--faint`. It looks at weaker edges and reads more frames, so it takes a little longer.

**Two readers.** If both Vision and PaddleOCR are installed, the second one checks the first automatically (`--second-engine none` turns it off). When two different programs agree, they are almost always right, so only the disagreements need a look. High confidence reported by a single reader guarantees nothing: check numbers on the picture every time.

**Bilingual subtitles** (one language above another) are written to two files by `--split-scripts` if they use different scripts, such as Korean and English. Name both: `--lang ko,en`, the main one first. The second language is a free check of meaning.

**Position tells what it is.** Bottom centre is dialogue; the top is usually a second speaker, a radio or a phone; the side is a song or a caption.

What readers cannot do: handwriting, heavily stylised letters, vertical text. Look at such places on an enlarged picture. `contact_sheet.py` of `working-with-video-files` makes pictures from chosen moments, each with its time, and `--zoom` with the region of the subtitles puts many strips on one sheet:

```
contact_sheet.py movie.mkv 1:23 4:07 12:30 --zoom 10%:82%:80%:14% --columns 2 --rows 10 -o strips.png
```

To read a single picture, use `ocr.py frame.png --lang ja`; `ocr.py --list --lang ja` shows which readers know the language.

## Speech

```
transcribe.py movie.mkv --lang ja -o movie.asr.srt --prompt "Aya, Kenji, Akatsuki station"
```

The result is `movie.asr.srt` for reading and `movie.asr.json` with a confidence for every segment, and with `--words` the time of every word. The other tools read both.

- **Do it even when there are subtitles.** It shows speech without a subtitle: shouts, distant voices, phone calls, sentences the publisher left out.
- `--prompt` with proper names, separated by commas, improves their spelling a lot: every place where something sounds almost like one of them is heard once more. That may take half as long again. Give the names of this film, not only those of the main characters. The picture or the glossary still has the last word on a name.
- **Speech recognition invents text in silence and music**: thanks for watching, requests to subscribe, signatures of subtitle communities, one sentence repeated many times. The tool leaves suspicious segments out of the SRT and keeps them in the JSON file with the reason.
- A line known only from the transcript needs a second pass on that stretch alone, without the prompt: `transcribe.py movie.mkv --lang ja --start 12:30 --end 13:10 -o check.srt`. Real speech comes back the same; invented text usually disappears or changes.
- Singing is transcribed badly. Take lyrics from the screen or from a published source.
- **Several languages in one film**: run it separately on each stretch with the language set. `--lang auto` listens to several places and picks a single language for the whole file, the one with most of the text.

**When there is only sound** (a lecture, an interview, a podcast), the transcript is the base. Make it twice with different settings or models and settle the differences by listening. Look up names and terms on the web, in the description of the recording and on slides (`read_screen_text.py`).

## Text on screen

```
read_screen_text.py movie.mkv --lang ko,en --skip 10%:82%:80%:14% -o movie.screen
```

The list has times, places in the picture and texts. Choose what the viewer is meant to read:

| Take | Leave out |
|---|---|
| titles, chapters, narration cards, notices to the viewer ("based on the novel by…", a warning) | logos, watermarks; licence and copyright screens, unless the user wants every card translated |
| captions with names, places, dates | credits, small interface labels |
| messages, letters, documents in close-up | background signs without meaning for the scene |
| signs and screens somebody reacts to | text that repeats the dialogue of that moment |

Limits are exact to the frame, except those marked with `~`: there the text moves, so they are exact only to a second. For one such text read a short stretch densely: `--start 1:23 --end 1:30 --fps 25 -o sign`, with the frame rate of the film as `--fps`.

An agent can do the choosing (`assets/agent-prompts/screen-text.md`). Its answer becomes cues with `cues.py create … --screen screen.result.txt`, or later with `cues.py fix cues.json screen.result.txt`.

## Subtitles from another release

Subtitles made for another release fit only after you know how the releases differ: a constant offset, a different speed, missing parts. `compare_releases.py` of `working-with-video-files` measures it; for subtitles alone `subtitle_files.py offset` is enough: it finds an offset, a different speed and missing parts from the times of the lines.
Files re-uploaded to video sites are sometimes cut into pieces and reordered on purpose. Before building on such a file, run `compare_releases.py scrambled`.

## Time, memory and disk

What one hour of film needs, as a rough guide:

| | Vision (macOS) | only PaddleOCR, two processes, no graphics card | Memory of one PaddleOCR process |
|---|---|---|---|
| `inspect_source.py` | under a minute | a few minutes | 6 GB |
| `read_burned_subtitles.py` | about 10 minutes | half an hour to an hour | 1–2 GB |
| `read_screen_text.py`, one frame per second | about 10 minutes | one and a half to two and a half hours | 6 GB, less with a smaller `--area` |

- If reading whole pictures takes too long, read fewer (`--fps 0.5`) or only the part that matters (`--area`).
- Transcribing one hour with `large-v3` takes ten minutes to an hour on a graphics card or an Apple chip, about half an hour in the middle, and several hours on a processor. Music and noise make it slower, because Whisper tries again there.
- `subtitle_files.py` needs seconds; only `--on-black` takes several minutes for a long film, because it makes a picture for every frame.
- Everything resumes with the same command after an interruption.
- **Memory is the one thing that can freeze a computer.** Next to PaddleOCR (see the table; Vision needs less than 1 GB) a large Whisper model takes up to 12 GB. The tools calculate how many processes fit, but they cannot know what you start next: do not run two heavy readings at once.
- A 4K film needs no preparation: the tools reduce large pictures themselves, and the text comes out the same.
- PaddleOCR downloads its models (up to 0.2 GB) the first time it reads a language, also when it is only the second reader. Ask the user first, or keep it out with `--second-engine none`. Vision downloads nothing.
