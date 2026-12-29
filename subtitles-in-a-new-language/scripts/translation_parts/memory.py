"""memory.py -- sentences of earlier material with their translations: the same should sound the same."""
from __future__ import annotations

import difflib
import re

from common.languages import Language, language_of_file, words
from common.subtitles import plain_text, read_subtitles
from common.system import fail
from cue_parts.sources import read_speech, said_during

SIMILAR = 0.86              # sentences that agree this much are shown as similar
SHORTEST_SIMILAR = 8        # letters; shorter sentences are too often similar by chance
SAME_TIME = 0.05            # s; two files belong together line by line when their times agree this well


def sentence_key(text: str) -> str:
    """The words alone: punctuation, capitals and line breaks do not make another sentence."""
    return " ".join(words(text))


def _split_paths(text: str) -> list[str]:
    """"old.ja.srt:old.de.srt" -> both paths. The colon after a Windows drive letter does not separate."""
    return re.findall(r"[A-Za-z]:[\\/][^:]*|[^:]+", text)


class Memory:
    """Made from groups like "old.ja.srt:old.de.srt:old.en.srt": the source first, then its translations."""

    def __init__(self, groups: list[str], targets: list[Language]):
        self.sentences: dict[str, tuple[str, dict[str, list[str]]]] = {}    # key -> (sentence, translations)
        for group in groups:
            source, *translations = _split_paths(group)
            if not translations:
                fail(f"--memory {group}: expected the source and its translation, e.g. old.ja.srt:old.de.srt")
            for path in translations:
                lang = language_of_file(path) or (targets[0] if len(targets) == 1 else None)
                if lang is None:
                    fail(f"--memory: the name {path} does not say its language; expected e.g. old.de.srt")
                if lang in targets:
                    self._add(source, path, lang)

    def _add(self, source: str, translation: str, lang: Language) -> None:
        """Pair two files: line by line when they have the same times, otherwise by what is shown together."""
        originals, translated = read_subtitles(source), read_subtitles(translation)
        same_times = len(originals) == len(translated) and all(
            abs(a.start - b.start) < SAME_TIME for a, b in zip(originals, translated))
        speech = [] if same_times else read_speech(translation)
        for i, original in enumerate(originals):
            cue = {"start": original.start, "end": original.end, "kind": "dialogue"}
            text = plain_text(translated[i].text) if same_times else said_during(cue, speech)
            key = sentence_key(original.text)
            if key and text:
                _, translations = self.sentences.setdefault(key, (plain_text(original.text), {}))
                if text not in translations.setdefault(lang.code, []):
                    translations[lang.code].append(text)

    def same(self, text: str) -> dict[str, list[str]]:
        """Translations of the same sentence, by language."""
        return self.sentences.get(sentence_key(text), ("", {}))[1]

    def similar(self, text: str) -> tuple[str, dict[str, list[str]]]:
        """The most similar sentence and its translations; empty when there is none."""
        key = sentence_key(text)
        if len(key) < SHORTEST_SIMILAR:
            return "", {}
        shortest, longest = len(key) * SIMILAR / (2 - SIMILAR), len(key) * (2 - SIMILAR) / SIMILAR
        candidates = [known for known in self.sentences if shortest <= len(known) <= longest]
        found = difflib.get_close_matches(key, candidates, 1, SIMILAR)
        return self.sentences[found[0]] if found else ("", {})
