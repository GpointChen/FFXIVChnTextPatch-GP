"""Double-click entry point for the Windows desktop patch tool."""

import os
from pathlib import Path

from ffxiv_patch.desktop import launch


if __name__ == "__main__":
    project = Path(__file__).resolve().parent
    os.chdir(project)
    raise SystemExit(launch(project / "ffxiv-settings.json", project / "conf" / "global.properties"))
