"""stylist.py -- decides how every subtitle looks, and writes it as events of an ASS file.

  stylist = Stylist(settings, screen, typesetter, cues)
  styled = stylist.prepare(text)              look and size; styled.block then gets a place from layout.py
  stylist.events(styled)                      the lines of the ASS file
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from common.languages import wrap
from common.system import fail

from .ass_file import BACKGROUND, HIDING, TEXT, Event, fade_tag, rectangle
from .layout import BOTTOM, SPOKEN, Block, Box, Screen
from .lines import Typesetter
from .people import colours_of_lines
from .picture import field_over, original_place
from .settings import Look, Settings
from .texts import SAME_START, Text

PADDING_X, PADDING_Y = 14, 10   # room between a text and the edge of its field; high accents use it too
SIDE_CARD = 0.07                # a card further from the middle (part of the width) is a document or a screen
SMALLEST_IN_BAR = 0.75          # dialogue gets no smaller than this part of its size to fit into a black bar
SHORT_OVERLAP = 0.5             # seconds; a text may end this much earlier to make room for the next one...
PART_KEPT = 0.7                 # ...but it keeps at least this part of its time


@dataclass
class Styled:
    """A subtitle with its look and its place."""
    text: Text
    style: str                              # name of a style in the style file
    lines: list[tuple[str, str]]            # (line, its style): in a name caption the styles differ
    block: Block                            # how much room it needs, and where it stands
    original: Box | None                    # where the film shows the original
    hidden: Box | None                      # part of a black bar painted over, because the original is there


def earliest_end(text: Text) -> float:
    """When a text may disappear if another one needs its place. Time that was added only for easier reading,
    after the voice or the original has ended, can always be taken back."""
    added = text.end - text.cue["end"] if abs(text.start - text.cue["start"]) <= SAME_START else 0
    return text.end - max(added, min(SHORT_OVERLAP, (1 - PART_KEPT) * (text.end - text.start)))


def style_title(style: str) -> str:
    """Name of a style in the ASS file: "sign" -> "Sign"."""
    return style[:1].upper() + style[1:]


class Stylist:
    """Styles the subtitles of one film in one language."""

    def __init__(self, settings: Settings, screen: Screen, typesetter: Typesetter, cues: list[dict]):
        self.screen, self.typesetter = screen, typesetter
        self.voices = colours_of_lines(cues, settings)
        self.styles = dict(settings.styles)
        self.styles["dialogue"] = self._fitting_the_bars(self.styles["dialogue"])

    def _fitting_the_bars(self, look: Look) -> Look:
        """All dialogue gets the size at which two lines fit into a black bar, unless that is too small."""
        for bar in filter(None, (self.screen.upper_bar, self.screen.lower_bar)):
            part = (bar.height - 2 * PADDING_Y) / (2 * self.typesetter.font_size(look))
            if SMALLEST_IN_BAR <= part < 1:
                look = replace(look, size=int(look.size * part))
        return look

    # ------------------------------------------------------------ before the place is known

    def prepare(self, text: Text) -> Styled:
        """Choose the look and measure how much room the text needs."""
        original = original_place(text.cue, text.position, self.screen)
        bar = self.screen.bar(text.position > 6)
        in_bar = bool(original and bar and text.kind in SPOKEN and original.meets(bar))
        style = self._style_for(text, original)
        lines = self._lines(text, style)
        looks = [self.styles[line_style] for _, line_style in lines]
        width = max((self.typesetter.width(line, look) for (line, _), look in zip(lines, looks)), default=0)
        height = sum(self.typesetter.font_size(look) for look in looks)
        block = Block(text.number, text.start, text.end, text.kind, len(lines), width + 2 * PADDING_X,
                      height + 2 * PADDING_Y, text.position, None if in_bar else original,
                      bool(text.cue.get("device")), earliest_end(text))
        return Styled(text, style, lines, block, original, field_over(original, bar) if in_bar else None)

    def _style_for(self, text: Text, original: Box | None) -> str:
        """The style the cue asks for, or the one of its kind."""
        wanted = text.cue.get("style")
        if wanted and wanted not in self.styles:
            fail(f"Cue {text.cue['n']} asks for the style \"{wanted}\", but the style file only has "
                 f"{', '.join(self.styles)}")
        if wanted or text.cue.get("ad"):
            return wanted or "ad"
        if text.kind == "card" and original and abs(original.middle / self.screen.width - 0.5) > SIDE_CARD:
            return "sign"                   # not a narration in the middle, but a document or a screen
        return text.kind

    def _lines(self, text: Text, style: str) -> list[tuple[str, str]]:
        """Lines that fit the picture. In a name caption the first is the name, the others say who it is."""
        first, *others = text.text.split("\n") if style == "name" else [text.text]
        role = "\n".join(wrap(line, self.typesetter.lang) for line in others)
        room = self.screen.usable.width - 2 * PADDING_X
        return [(line, line_style) for part, line_style in ((first, style), (role, "role"))
                for line in self.typesetter.fit(part, self.styles[line_style], room)]

    # ------------------------------------------------------------ when the place is known

    @property
    def usual_bottom(self) -> float:
        """Height of the lower edge of dialogue when nothing is in its way."""
        return self.screen.dialogue_area.bottom - PADDING_Y

    def ass_styles(self, styled: Styled) -> dict[str, Look]:
        """The styles this subtitle uses in the ASS file, its main one first. Dialogue has one per speaker."""
        name, look = style_title(styled.style), self.styles[styled.style]
        if styled.style == "dialogue" and styled.text.cue["n"] in self.voices:
            voice, colour = self.voices[styled.text.cue["n"]]
            name, look = f"{name} {voice.replace(',', ' ')}", replace(look, colour=colour)
        others = {style for _, style in styled.lines if style != styled.style}
        return {name: look, **{style_title(style): self.styles[style] for style in others}}

    def events(self, styled: Styled) -> list[Event]:
        """The lines of the ASS file for one subtitle: the text, its background, a field over the original."""
        block, (name, look) = styled.block, next(iter(self.ass_styles(styled).items()))
        fade = fade_tag(look, block.end - block.start)
        tags = self._place_tag(block) + fade + ("\\i1" if block.from_device else "")
        words = (f"{{{tags}}}" if tags else "") + self._words(styled)
        result = [Event(TEXT, block.start, block.end, name, words, styled.text.cue.get("speaker") or "")]
        if look.background and not styled.hidden:
            result.append(rectangle(BACKGROUND, block.start, block.end, block.place, look.background_colour,
                                    look.background, fade))
        if styled.hidden:
            field = styled.hidden
            if block.place.meets(field):
                field = field.joined_with(block.place)
            result.append(rectangle(HIDING, block.start, block.end, field, "000000", 100))
        return result

    def _place_tag(self, block: Block) -> str:
        """Dialogue in its usual place needs no tag, because its style says where it stands."""
        place, column, row = block.place, (block.anchor - 1) % 3, (block.anchor - 1) // 3
        x = (place.left + PADDING_X, place.middle, place.right - PADDING_X)[column]
        y = (place.bottom - PADDING_Y, (place.top + place.bottom) / 2, place.top + PADDING_Y)[row]
        if block.kind == "dialogue" and block.anchor == BOTTOM and abs(y - self.usual_bottom) < 1:
            return ""
        return f"\\an{block.anchor}\\pos({x:.0f},{y:.0f})"

    def _words(self, styled: Styled) -> str:
        """All lines as one ASS text. Tags mark a change of style and a size that is not the usual one."""
        result, current, factor = [], "", styled.block.size
        for line, style in styled.lines:
            look, tags = self.styles[style], ""
            if style != current:
                tags += f"\\r{style_title(style)}" if current else ""
                tags += f"\\fs{self.typesetter.font_size(look, factor)}" if factor != 1 else ""
                current = style
            result.append((f"{{{tags}}}" if tags else "") + self.typesetter.write(line, look, factor))
        return "\\N".join(result)
