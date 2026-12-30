"""starting.py -- the step "new": a folder with settings and the draft of the script."""
from __future__ import annotations

import argparse

from common.languages import language, language_of_file
from common.media import duration, streams
from common.subtitles import read_subtitles
from common.system import fail, write_file

from . import numbering
from .drafting import draft, read_lines
from .project import (SETTINGS_FILE, Project, Settings, command as next_command, counted, describe_tracks,
                      original_track, relative_to)
from .returning import earlier_scenes, find_returning

MODEL = "eleven_v4"                                         # understands tone tags such as [calm]
VOICES = {"Bill": "pqHfZKP75CvOlQylNhV4"}                   # one of the ready voices of the service
VOICE_SETTINGS = {"stability": 0.8, "similarity_boost": 0.8}            # high stability: an even narrator


def new(options: argparse.Namespace) -> int:
    """The step "new". Recordings that are already in the folder always stay: they have cost money."""
    folder, video, subtitles = options.folder, options.video, options.subtitles
    for file, what in ((video, "film"), (subtitles, "subtitles")):
        if file and not file.is_file():
            fail(f"No such {what}: {file}", 2)
    existing = [name for name in (SETTINGS_FILE, "script.txt") if (folder / name).exists()]
    if existing and not options.overwrite:
        fail(f"{folder} already has {' and '.join(existing)}; --overwrite starts again (recordings stay)", 2)
    lang = language(options.lang) if options.lang else language_of_file(subtitles)
    if not lang:
        fail(f"Which language is {subtitles.name} in? Add --lang, for example --lang de", 2)

    project = Project(folder, Settings(
        video=relative_to(folder, video) if video else "", track=options.track or "0:a:0",
        subtitles=relative_to(folder, subtitles), language=lang.code, model=options.model or MODEL,
        cues=relative_to(folder, options.cues) if options.cues else "",
        earlier=[relative_to(folder, place) for place in options.earlier],
        voice=options.voice or next(iter(VOICES)), voices=VOICES, voice_settings=VOICE_SETTINGS))
    if video:
        original_track(project)                             # stops here if there is no such track
    found = read_subtitles(subtitles)
    lines, back = read_lines(found, options.cues), find_returning(found, earlier_scenes(project))
    text = draft(lines, lang, duration(video) if video else lines[-1].end, back)
    project.save()
    write_file(project.script_file, text)
    numbering.remember(project)
    _describe(project, text, chosen_track=bool(options.track))
    for group in back:
        print(f"Taken over from {group.source}{', with its recordings' if group.is_recorded else ''}: "
              f"lines {group.here}-{group.lines_here[-1]}")
    return 0


def _describe(project: Project, text: str, chosen_track: bool) -> None:
    settings, rows = project.settings, text.splitlines()
    scenes = sum(row.startswith("== ") for row in rows)
    unread = sum(row.startswith("- ") for row in rows)
    print(f"{project.settings_file}: voice {settings.voice}, model {settings.model}, "
          f"language {project.language.name}\n"
          f"{project.script_file}: draft with {counted(scenes, 'scene')}, {counted(unread, 'line')} not read")
    found = streams(project.video, "audio") if settings.video else []
    if len(found) > 1 and not chosen_track:
        print(f"The film has several soundtracks; the voice will lie over {settings.track}. "
              f"Another one: --track. {describe_tracks(found)}")
    print(f"Next: rewrite script.txt for speaking and shorten it to the room there is, then:\n"
          f"  {next_command('check', project.folder)}")
