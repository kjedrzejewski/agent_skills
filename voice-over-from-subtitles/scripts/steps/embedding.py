"""embedding.py -- the step "embed": the film with the voice-over as its first sound track.

Picture, the original soundtrack and all other tracks are copied without a change.
"""
from __future__ import annotations

import json
from pathlib import Path

from common.media import streams
from common.packaging import Entry, described_track, package
from common.system import write_file

from .mixing import is_current, mix
from .project import Project, original_track, relative_to


def embed(project: Project, plan: dict, output: Path, subtitles: list[str], keep_subtitles: bool,
          overwrite: bool) -> int:
    """The step "embed". `subtitles` are added; `keep_subtitles` = those of the film stay too."""
    film, lang = project.need(project.video, "film"), project.language
    texts = [described_track(text, "subtitle") for text in subtitles]
    if not is_current(project, plan):
        mix(project, plan, None, overwrite=True)
    voice = Entry("audio", project.mix_file, "0:a:0", "aac", language=lang.code,
                  title=f"{lang.native} (voice-over)", default=True)
    under_the_voice = [stream["index"] for stream in streams(film, "audio")].index(original_track(project)["index"])
    package(film, output, [voice], texts, keep_subtitles=keep_subtitles,
            titles={f"0:a:{under_the_voice}": "Original"}, overwrite=overwrite)
    levels = json.loads(project.levels_file.read_text(encoding="utf-8"))
    levels["film"] = relative_to(project.folder, output)        # for the step "status"
    write_file(project.levels_file, json.dumps(levels, indent=1) + "\n")
    return 0
