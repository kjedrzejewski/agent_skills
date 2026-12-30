"""memory.py -- sentences of earlier material with their translations: the same should sound the same.

  same, similar     hints for the translator
  finished          songs, advertisements and cards that come back word for word, with their translation
"""
from __future__ import annotations

import difflib
import re

from common.languages import Language, language_of_file, syllables, words
from common.subtitles import plain_text, read_subtitles
from common.system import fail
from cue_parts.cue_file import PICTURE_KINDS
from cue_parts.sources import read_speech, said_during

SIMILAR = 0.86              # sentences that agree this much are shown as similar
SHORTEST_SIMILAR = 8        # letters; shorter sentences are too often similar by chance
SAME_TIME = 0.05            # s; two files belong together line by line when their times agree this well
RECOGNISED_ALONE = 6        # syllables; a shorter line comes back only together with one of its neighbours
AD_MARK = re.compile(r"^\[[^\]\n]{1,30}\]\s*")         # "[Ad] ", which "assemble" puts before advertisements


def sentence_key(text: str) -> str:
    """The words alone: punctuation, capitals and line breaks do not make another sentence."""
    return " ".join(words(text))


def _split_paths(text: str) -> list[str]:
    """"old.ja.srt:old.de.srt" -> both paths. The colon after a Windows drive letter does not separate."""
    return re.findall(r"[A-Za-z]:[\\/][^:]*|[^:]+", text)


def _without_mark(text: str, cue: dict) -> str:
    """The mark of an advertisement is not a part of its translation; "assemble" adds it."""
    return AD_MARK.sub("", text) if cue.get("ad") and not AD_MARK.match(cue["text"]) else text


class Memory:
    """Made from groups like "old.ja.srt:old.de.srt:old.en.srt": the source first, then its translations."""

    def __init__(self, groups: list[str], targets: list[Language]):
        self.sentences: dict[str, tuple[str, dict[str, list[str]]]] = {}    # key -> (sentence, translations)
        self.files: list[list[tuple[str, dict[str, str]]]] = []     # each in its order: (key, language -> text)
        for group in groups:
            source, *translations = _split_paths(group)
            if not translations:
                fail(f"--memory {group}: expected the source and its translation, e.g. old.ja.srt:old.de.srt")
            self.files.append([(sentence_key(line.text), {}) for line in read_subtitles(source)])
            for path in translations:
                lang = language_of_file(path) or (targets[0] if len(targets) == 1 else None)
                if lang is None:
                    fail(f"--memory: the name {path} does not say its language; expected e.g. old.de.srt")
                if lang in targets:
                    self._add(source, path, lang)

    def _add(self, source: str, translation: str, lang: Language) -> None:
        """Pair two files, the source being the last one of `files`: line by line when they have the same times,
        otherwise by what is shown together."""
        originals, translated = read_subtitles(source), read_subtitles(translation)
        same_times = len(originals) == len(translated) and all(
            abs(a.start - b.start) < SAME_TIME for a, b in zip(originals, translated))
        speech = [] if same_times else read_speech(translation)
        for i, original in enumerate(originals):
            cue = {"start": original.start, "end": original.end, "kind": "dialogue"}
            text = plain_text(translated[i].text) if same_times else said_during(cue, speech)
            key = sentence_key(original.text)
            if key and text:
                self.files[-1][i][1][lang.code] = text
                _, translations = self.sentences.setdefault(key, (plain_text(original.text), {}))
                if text not in translations.setdefault(lang.code, []):
                    translations[lang.code].append(text)

    def same(self, text: str) -> dict[str, list[str]]:
        """Translations of the same sentence, by language."""
        return self.sentences.get(sentence_key(text), ("", {}))[1]

    def finished(self, cues: list[dict]) -> dict[int, dict[str, str]]:
        """Translations that can be taken over as they are: number of the cue -> language -> text. Dialogue
        outside advertisements is never among them, because the same words may mean something else there. A line
        that occurs twice with different translations gets the one from the same place of the song."""
        fixed = [cue for cue in cues if cue["kind"] in ("song", *PICTURE_KINDS) or cue.get("ad")]
        keys = [sentence_key(cue["text"]) for cue in fixed]
        found: dict[int, dict[str, str]] = {}
        for earlier in self.files:
            matcher = difflib.SequenceMatcher(None, keys, [key for key, _ in earlier], autojunk=False)
            for here, there, size in matcher.get_matching_blocks():
                for cue, (key, translations) in zip(fixed[here:here + size], earlier[there:there + size]):
                    if key and (size > 1 or syllables(cue["text"]) >= RECOGNISED_ALONE):
                        texts = found.setdefault(cue["n"], {})
                        texts.update({code: _without_mark(text, cue) for code, text in translations.items()
                                      if code not in texts})
        return {number: texts for number, texts in found.items() if texts}

    def similar(self, text: str) -> tuple[str, dict[str, list[str]]]:
        """The most similar sentence and its translations; empty when there is none."""
        key = sentence_key(text)
        if len(key) < SHORTEST_SIMILAR:
            return "", {}
        shortest, longest = len(key) * SIMILAR / (2 - SIMILAR), len(key) * (2 - SIMILAR) / SIMILAR
        candidates = [known for known in self.sentences if shortest <= len(known) <= longest]
        found = difflib.get_close_matches(key, candidates, 1, SIMILAR)
        return self.sentences[found[0]] if found else ("", {})
