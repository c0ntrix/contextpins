from pathlib import Path


def version(): return 1


def inventory(root):
    """List files beneath root by relative POSIX path and size in bytes."""
    root = Path(root)
    return sorted(
        (path.relative_to(root).as_posix(), path.stat().st_size)
        for path in root.rglob("*")
        if path.is_file()
    )
