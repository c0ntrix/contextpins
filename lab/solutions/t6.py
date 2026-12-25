import os
from pathlib import Path


def version(): return 1


def inventory(root):
    """List relative file paths and byte sizes, skipping .scratch directories."""
    root = Path(root)
    if root.name == ".scratch":
        return []

    files = []
    for directory, subdirs, names in os.walk(root):
        if ".scratch" in subdirs:
            subdirs.remove(".scratch")
        for name in names:
            path = Path(directory) / name
            if path.is_file():
                files.append((path.relative_to(root).as_posix(), path.stat().st_size))
    return sorted(files)
