"""returning.py -- scenes that come back: the same advertisement, recap or announcement as in an earlier film.

  earlier_scenes(project)            scenes of other voice-overs, each with the subtitles it was written for
  find_returning(subtitles, groups)  where the same subtitles stand in the new film
  Group.rows(name)                   such scenes as rows for script.txt

A recording belongs to the exact text of its scene, so such a scene is taken over as a whole, word for word. Then
nobody has to write it again, and nothing has to be recorded or paid for again.
"""
from __future__ import annotations

import contextlib
import io
from dataclasses import dataclass, replace

from common.media import clock
from common.subtitles import Subtitle, plain_text

from . import numbering
from .project import Project, open_project
from .recording import load, takes
from .script import Scene, Script, read_script

WORTH_IT = 20               # characters; a shorter text may be the same by chance


@dataclass
class Group:
    """Scenes that cover the same lines, such as a scene and its repair, and where they stand in the new film."""
    source: str                     # the voice-over they come from
    script: Script
    scenes: list[Scene]
    first: int                      # their lines there
    last: int
    is_recorded: bool = False
    here: int = 0                   # number of their first line in the new film
    later: float = 0.0              # how much later they come here [s]

    @property
    def lines(self) -> range:
        return range(self.first, self.last + 1)

    @property
    def lines_here(self) -> range:
        return range(self.here, self.here + len(self.lines))

    def texts(self) -> list[str]:
        return [_as_compared(self.script.subtitles[number - 1]) for number in self.lines]

    def is_complete(self) -> bool:
        """Whether every line is read here or left out on purpose."""
        read = {number for scene in self.scenes for sentence in scene.sentences if not sentence.muted
                for number in range(sentence.first, sentence.last + 1)}
        return all(number in read or number in self.script.unread for number in self.lines)

    def rows(self, name: str) -> list[str]:
        """The scenes for script.txt, called S07, S07a, S07b… when `name` is S07."""
        step, rows = self.here - self.first, []
        for place, scene in enumerate(self.scenes):
            options = "".join(f"{key}={value}, " for key, value in scene.options.items()).rstrip(", ")
            letter = chr(ord("a") + place - 1) if place else ""
            rows.append(f"\n== {name}{letter} {f'{{{options}}} ' if options else ''}the same as {scene.name} in "
                        f"{self.source}; unchanged it needs no new recording")
            for sentence in scene.sentences:
                first, last = sentence.first + step, sentence.last + step
                own_time = sentence.cue != self.script.subtitles[sentence.first - 1].start
                rows.append(f"{'x ' if sentence.muted else ''}{'+' if sentence.goes_on else ''}{first}"
                            + (f"-{last}" if last > first else "")
                            + (f"@{clock(sentence.cue + self.later, 2)}" if own_time else "")
                            + f" | {sentence.written}")
        return rows + [f"- {number + step} | {self.script.unread[number]}" for number in self.lines
                       if number in self.script.unread]


def _as_compared(subtitle: Subtitle) -> str:
    """Line breaks, markup and capitals make no difference."""
    return " ".join(plain_text(subtitle.text).split()).casefold()


def _groups(source: str, other: Project, script: Script) -> list[Group]:
    """A repaired sentence has the same line numbers in two scenes. Such scenes only make sense together."""
    groups: list[Group] = []
    recorded = {take.name for take in takes(other, script) if load(other, take)}
    for scene in sorted(script.scenes, key=lambda scene: min(s.first for s in scene.sentences)):
        first, last = min(s.first for s in scene.sentences), max(s.last for s in scene.sentences)
        if groups and first <= groups[-1].last:
            groups[-1].last = max(groups[-1].last, last)
            groups[-1].scenes.append(scene)
        else:
            groups.append(Group(source, script, [scene], first, last))
    for group in groups:
        group.is_recorded = all(scene.name in recorded for scene in group.scenes)
    return groups


def earlier_scenes(project: Project) -> list[Group]:
    """The scenes of all other voice-overs in this language that can be taken over."""
    found = []
    for folder in project.other_folders():
        try:
            with contextlib.redirect_stderr(io.StringIO()):     # an unfinished folder is no help, and no obstacle
                other = open_project(folder)
                numbering.check(other)
                script = read_script(other)
        except SystemExit:
            continue
        if other.language == project.language:
            is_neighbour = folder.parent == project.folder.resolve().parent
            source = folder.name if is_neighbour else f"{folder.parent.name}/{folder.name}"
            found += [group for group in _groups(source, other, script)
                      if group.is_complete() and sum(map(len, group.texts())) >= WORTH_IT]
    return found


def find_returning(subtitles: list[Subtitle], groups: list[Group]) -> list[Group]:
    """The scenes whose subtitles occur here one after another; the longest ones first, those with a recording
    before those without, and none overlap."""
    texts, taken, found = [_as_compared(subtitle) for subtitle in subtitles], set(), []
    for group in sorted(groups, key=lambda group: (-sum(map(len, group.texts())), not group.is_recorded)):
        wanted = group.texts()
        for at in range(len(texts) - len(wanted) + 1):
            if texts[at:at + len(wanted)] == wanted and taken.isdisjoint(range(at + 1, at + len(wanted) + 1)):
                later = subtitles[at].start - group.script.subtitles[group.first - 1].start
                returned = _with_unread_neighbours(replace(group, here=at + 1, later=later), texts, taken)
                taken.update(returned.lines_here)
                found.append(returned)
    return sorted(found, key=lambda group: group.here)


def _with_unread_neighbours(group: Group, texts: list[str], taken: set[int]) -> Group:
    """Lines before and after the scenes that were left out there, such as a banner, are left out here, too."""
    def is_the_same(there: int, here: int) -> bool:
        return (there in group.script.unread and 1 <= here <= len(texts) and here not in taken
                and _as_compared(group.script.subtitles[there - 1]) == texts[here - 1])

    while is_the_same(group.first - 1, group.here - 1):
        group.first, group.here = group.first - 1, group.here - 1
    while is_the_same(group.last + 1, group.lines_here[-1] + 1):
        group.last += 1
    return group
