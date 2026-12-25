import os
from pathlib import Path


def version(): return 1


def inventory(root):
    """List relative file paths and byte sizes, skipping .scratch directories."""
    root = Path(root)
    entries = []
    for directory, subdirs, files in os.walk(root):
        directory = Path(directory)
        if directory.name == ".scratch":
            subdirs.clear()
            continue
        subdirs[:] = [name for name in subdirs if name != ".scratch"]
        for name in files:
            path = directory / name
            if path.is_file():
                entries.append((path.relative_to(root).as_posix(), path.stat().st_size))
    return sorted(entries)
