import os
from pathlib import Path


def version(): return 1


def inventory(root):
    """List file paths and byte sizes, skipping .scratch directories."""
    root = Path(root).absolute()
    if root.name == ".scratch":
        return []

    entries = []
    for directory, subdirs, files in os.walk(root):
        if ".scratch" in subdirs:
            subdirs.remove(".scratch")
        for name in files:
            path = Path(directory) / name
            if path.is_file():
                entries.append((path.relative_to(root).as_posix(), path.stat().st_size))
    return sorted(entries)
