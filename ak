#!/usr/bin/env -S python3 -I
"""Source checkout launcher. The installed version is a single executable zipapp."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alsokeep.cli import main  # noqa: E402

sys.exit(main())
