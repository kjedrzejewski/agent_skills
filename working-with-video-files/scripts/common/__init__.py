"""Finds the code that the skills share, so that the tools can write `from common.media import …`.

It is kept once, in the folder `shared` next to the folders of the skills. A copy inside the skill works too."""
import sys
from pathlib import Path

SOURCE = "https://github.com/kjedrzejewski/agent_skills"
SKILL = Path(__file__).resolve().parents[2]

if sys.version_info < (3, 10):
    raise SystemExit(f"The tools need Python 3.10 or newer; this is {sys.version.split()[0]}.")
_found = [place for place in (SKILL.parent / "shared", SKILL / "shared") if (place / "media.py").is_file()]
if not _found:
    raise SystemExit(f"The folder \"shared\" is missing. The tools need it next to the folder {SKILL}\n"
                     f"or inside it. Take it from {SOURCE}")
__path__.append(str(_found[0]))
