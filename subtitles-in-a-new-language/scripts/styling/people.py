"""people.py -- who speaks, who talks to whom, and in which colours their lines appear.

  exchanges(cues)                    how often two people answer each other
  colours_of_lines(cues, …)          the colour of every line of dialogue
  suggest_colours(films, …)          a colour for everybody who talks much, clearly different for partners
  who_talks_to_whom(films, …)        the table printed by "style.py speakers"
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from .settings import Settings

ANSWER = 8.0                    # seconds; a line that starts this soon after another person's line answers it
CONVERSATION_PAUSE = 12.0       # seconds; after a longer pause a new conversation begins
CLEARLY_DIFFERENT = 30.0        # distance of two colours in CIE Lab; the smallest visible one is about 2
UNKNOWN = "?"                   # name of a speaker nobody could recognise


def person(speaker: str) -> str:
    """The name without remarks in brackets: "Aya (on the phone)" -> "Aya"."""
    return re.sub(r"\s*[(（\[].*", "", speaker) or speaker


def dialogue_with_speakers(cues: list[dict]) -> list[dict]:
    """Dialogue whose speaker is known, in order of time. Advertisements do not count: they have speakers of
    their own."""
    return sorted((cue for cue in cues
                   if cue["kind"] == "dialogue" and cue.get("speaker") and not cue.get("ad")),
                  key=lambda cue: (cue["start"], cue["end"]))


def exchanges(cues: list[dict]) -> Counter:
    """{(person, person): how often one of them speaks right after the other}; names in alphabetical order."""
    pairs: Counter = Counter()
    lines = dialogue_with_speakers(cues)
    for earlier, later in zip(lines, lines[1:]):
        pair = tuple(sorted((person(earlier["speaker"]), person(later["speaker"]))))
        if pair[0] != pair[1] and later["start"] - earlier["end"] < ANSWER:
            pairs[pair] += 1
    return pairs


def count_lines(films: list[list[dict]]) -> Counter:
    return Counter(person(cue["speaker"]) for cues in films for cue in dialogue_with_speakers(cues))


def count_exchanges(films: list[list[dict]]) -> Counter:
    return sum((exchanges(cues) for cues in films), Counter())


# ---------------------------------------------------------------- colours

def colour_of(speaker: str, settings: Settings) -> str | None:
    return settings.speakers.get(speaker) or settings.speakers.get(person(speaker))


def colours_of_lines(cues: list[dict], settings: Settings) -> dict[int, tuple[str, str]]:
    """{number of the cue: (whose colour it is, colour)}. People without a colour of their own get the colours
    "others" in turn, counted anew in every conversation, so that two of them can be told apart."""
    result: dict[int, tuple[str, str]] = {}
    conversation: list[str] = []
    last_end = 0.0
    for cue in dialogue_with_speakers(cues):
        speaker, colour = cue["speaker"], colour_of(cue["speaker"], settings)
        if colour:
            result[cue["n"]] = person(speaker), colour
            continue
        if cue["start"] - last_end > CONVERSATION_PAUSE:
            conversation = []
        if speaker not in conversation:
            conversation.append(speaker)
        place = conversation.index(speaker) % len(settings.others)
        result[cue["n"]] = f"other {place + 1}", settings.others[place]
        last_end = cue["end"]
    return result


def lab(colour: str) -> tuple[float, float, float]:
    """Colour in CIE Lab, a scale in which equal distances look equally different."""
    def linear(value: int) -> float:
        share = value / 255
        return share / 12.92 if share <= 0.04045 else ((share + 0.055) / 1.055) ** 2.4

    def bent(share: float) -> float:
        return share ** (1 / 3) if share > 0.008856 else 7.787 * share + 16 / 116

    red, green, blue = (linear(int(colour[i:i + 2], 16)) for i in (0, 2, 4))
    x = bent((0.4124 * red + 0.3576 * green + 0.1805 * blue) / 0.9505)
    y = bent(0.2126 * red + 0.7152 * green + 0.0722 * blue)
    z = bent((0.0193 * red + 0.1192 * green + 0.9505 * blue) / 1.0888)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def likeness(colour: str, other: str) -> float:
    """1 = the same colour, 0 = clearly different."""
    distance = sum((a - b) ** 2 for a, b in zip(lab(colour), lab(other))) ** 0.5
    return max(0.0, 1 - distance / CLEARLY_DIFFERENT)


def suggest_colours(films: list[list[dict]], settings: Settings, least: int | None) -> dict[str, str]:
    """Colours for everybody with enough lines, those who talk most first. Colours given before stay."""
    lines, pairs = count_lines(films), count_exchanges(films)
    least = least or min(10, max(2, sum(lines.values()) // 20))
    colours = dict(settings.speakers)
    for name, count in lines.most_common():
        if count < least or name in colours or name == UNKNOWN:
            continue
        partners = {(set(pair) - {name}).pop(): times for pair, times in pairs.items() if name in pair}

        def confusion(colour: str) -> tuple[float, int]:
            """How easily the colour is taken for that of a partner; how many lines have it already."""
            similar = sum(times * likeness(colour, colours[other]) for other, times in partners.items()
                          if other in colours)
            return similar, sum(lines[other] for other in colours if colours[other] == colour)

        unused = [colour for colour in settings.palette if colour not in colours.values()]
        colours[name] = min(unused or settings.palette, key=confusion)
    return colours


# ---------------------------------------------------------------- the table

def who_talks_to_whom(films: list[list[dict]], settings: Settings, least: int) -> str:
    """Speakers with their colours and partners, then what may confuse the viewer."""
    lines, pairs = count_lines(films), count_exchanges(films).most_common()
    partners = defaultdict(list)
    for (a, b), times in pairs:
        partners[a].append(f"{b} {times}")
        partners[b].append(f"{a} {times}")
    shown = [(name, count) for name, count in lines.most_common() if count >= least]
    rows = ["lines  colour  speaker"]
    rows += [f"{count:5}  {colour_of(name, settings) or 'grey':<6}  {name}   "
             f"talks to: {', '.join(partners[name][:6]) or '-'}" for name, count in shown]

    coloured = [(a, colour_of(a, settings), b, colour_of(b, settings), times) for (a, b), times in pairs]
    alike = [f"  {a} {colour}, {b} {other} ({times} exchanges)" for a, colour, b, other, times in coloured
             if times > 1 and colour and other and likeness(colour, other)]
    if alike:
        rows += ["", "Partners whose colours are the same or hard to tell apart:", *alike]
    without = [f"{name} ({count})" for name, count in shown if not colour_of(name, settings)]
    if without:
        rows += ["", f"Without a colour of their own, so they appear in grey: {', '.join(without)}"]
    return "\n".join(rows)
