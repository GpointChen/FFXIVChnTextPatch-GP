"""Double-click entry point for the Windows desktop patch tool."""

import os
from pathlib import Path
import sys

from ffxiv_patch.desktop import launch


if __name__ == "__main__":
    project = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    os.chdir(project)
    raise SystemExit(launch(project / "ffxiv-settings.json", project / "conf" / "global.properties"))
