"""embedding.py -- the step "embed": the film with the voice-over as its first sound track.

Picture, the original soundtrack and all other tracks are copied without a change.
"""
from __future__ import annotations

import argparse
import json

from common.media import streams
from common.packaging import (Entry, Extras, check_fonts, described_own_track, described_track,
                              package)
from common.system import write_file

from .mixing import is_current, mix
from .project import Project, original_track, relative_to


def embed(project: Project, plan: dict, options: argparse.Namespace) -> int:
    """The step "embed"."""
    film, lang, output = project.need(project.video, "film"), project.language, options.output
    texts = [described_track(text, "subtitle") for text in options.subtitles]
    described = [described_own_track(text, film) for text in options.describe]
    check_fonts(options.font, output)
    if not is_current(project, plan):
        mix(project, plan, None, overwrite=True)
    voice = Entry("audio", project.mix_file, "0:a:0", "aac", language=lang.code,
                  title=options.voice_title or f"{lang.native} (voice-over)", default=True)
    under_the_voice = [stream["index"] for stream in streams(film, "audio")].index(original_track(project)["index"])
    package(film, output, [voice], texts, Extras(fonts=options.font, title=options.title),
            keep_subtitles=not options.no_subtitles, titles={f"0:a:{under_the_voice}": "Original"},
            described=described, overwrite=options.overwrite)
    levels = json.loads(project.levels_file.read_text(encoding="utf-8"))
    levels["film"] = relative_to(project.folder, output)        # for the step "status"
    write_file(project.levels_file, json.dumps(levels, indent=1) + "\n")
    return 0
