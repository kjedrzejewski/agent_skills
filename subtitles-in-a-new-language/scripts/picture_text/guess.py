"""guess.py -- which language is a text in? A guess from its script and its commonest words."""
from __future__ import annotations

from common.languages import TABLE, Language, language, main_script, words

BY_SCRIPT = {"Kana": "ja", "Hang": "ko", "Hani": "zh", "Thai": "th", "Grek": "el", "Hebr": "he", "Arab": "ar",
             "Deva": "hi", "Beng": "bn", "Taml": "ta", "Telu": "te", "Cyrl": "ru"}
TRADITIONAL = set("這們來時會說還沒個對開關見點過話學國")      # common characters that simplified Chinese writes otherwise
ENOUGH = 0.12               # part of the words that must be articles, prepositions and the like of a language
DIFFERENT = 4               # and so many different ones: "by" and "to" alone are words of several languages
FEW_LETTERS = 12            # shorter texts tell nothing: "B 7" could be anything
NOT_AN_EXCEPTION = 0.2      # part of the texts in another script that makes the whole bilingual


def guess_language(texts: list[str]) -> Language | None:
    """The most likely language of texts in one script, or None when they do not tell."""
    text = " ".join(texts)
    script = main_script(text)
    if script == "Hani" and TRADITIONAL & set(text):
        return language("zh-Hant")
    counted = words(text)
    scores = {}
    for code, data in TABLE["languages"].items():
        small_words = set(f"{data.get('no_line_end', '')} {data.get('no_line_start', '')}".split())
        if data["script"] == script and len(small_words & set(counted)) >= DIFFERENT:
            scores[code] = sum(word in small_words for word in counted) / len(counted)
    best = max(scores, key=scores.get, default=None)
    if best and scores[best] >= ENOUGH:
        return language(best)
    return language(BY_SCRIPT[script]) if script in BY_SCRIPT else None


def guess_languages(texts: list[str]) -> list[Language]:
    """Languages of texts that may be bilingual: one for every script that is not just an exception."""
    by_script: dict[str, list[str]] = {}
    for text in texts:
        script = main_script(text)
        script = "Hani" if script == "Kana" else script             # Japanese uses both
        by_script.setdefault(script, []).append(text)
    common = [group for script, group in by_script.items()
              if script and len(group) >= max(2, NOT_AN_EXCEPTION * len(texts))
              and sum(map(str.isalpha, "".join(group))) >= FEW_LETTERS]
    guesses = [guess_language(group) for group in sorted(common, key=len, reverse=True)]
    return [guess for guess in guesses if guess]
