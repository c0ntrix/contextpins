"""Build an offline executable reproducibly or install a standalone project skill."""

import errno
import hashlib
import io
import os
import tempfile
import zipfile
from contextlib import ExitStack, suppress
from pathlib import Path

WHEEL = "websockets-15.0.1-py3-none-any.whl"
EXPECTED = "f7a866fbc1e97b5c617ee4116daaa09b722101d4a3c170c787450ba409f9736f"
SKILL = ("SKILL.md", "agents/openai.yaml")
NOTICES = (
    "README.md",
    "websockets.LICENSE",
    "async-timeout.LICENSE",
    "typeshed.LICENSE",
    "python.LICENSE",
)


def files(source):
    yield "LICENSE", (source / "LICENSE").read_bytes()
    yield "contextpins/panel.js", (source / "contextpins/panel.js").read_bytes()
    for name in NOTICES:
        yield "vendor/" + name, (source / "vendor" / name).read_bytes()
    for path in sorted((source / "contextpins").glob("*.py")):
        yield str(path.relative_to(source)), path.read_bytes()
    for name in ("__init__", "fixture", "scenarios", "runtime", "shared"):
        path = f"lab/{name}.py"
        yield path, (source / path).read_bytes()
    for name in SKILL:
        yield "skill/" + name, (source / "skills/contextpins" / name).read_bytes()
    wheel = (source / "vendor" / WHEEL).read_bytes()
    if hashlib.sha256(wheel).hexdigest() != EXPECTED:
        raise ValueError("Unexpected wheel digest. Use a clean source release.")
    with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
        for name in sorted(archive.namelist()):
            if (name.startswith("websockets/") and name.endswith(".py")) or "LICENSE" in name:
                yield name, archive.read(name)
    yield "__main__.py", b"from contextpins.cli import main\nraise SystemExit(main())\n"


def _archive(entries):
    tmp = io.BytesIO()
    tmp.write(b"#!/usr/bin/env -S python3 -ISB\n")
    with zipfile.ZipFile(tmp, "w") as archive:
        for name, blob in entries:
            info = zipfile.ZipInfo(name, (2026, 12, 25, 0, 0, 0))
            info.external_attr = 0o644 << 16
            archive.writestr(info, blob, compress_type=zipfile.ZIP_DEFLATED)
    return tmp.getvalue()


def _same_command(target, blob):
    """Only reuse our exact executable, never follow or execute a conflicting file."""
    import stat

    try:
        info = target.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            return False
        if not (info.st_mode & stat.S_IXUSR) or info.st_mode & 0o022 or info.st_size != len(blob):
            return False
        with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            return os.path.samestat(info, os.fstat(f.fileno())) and f.read(len(blob) + 1) == blob
    except OSError:
        return False


def _publish(directory, blob, *, reuse=False):
    """Make the complete executable visible at once, without replacing anything."""
    directory.mkdir(exist_ok=True, parents=True)
    target = directory / "contextpins"
    with tempfile.NamedTemporaryFile(dir=directory, prefix=".contextpins-") as stream:
        stream.write(blob)
        stream.flush()
        os.fchmod(stream.fileno(), 0o755)
        os.fsync(stream.fileno())
        try:
            os.link(stream.name, target)
        except FileExistsError:
            if reuse and _same_command(target, blob):
                return target
            raise FileExistsError(errno.EEXIST, "Already exists", str(target)) from None
    return target


def install(directory, entry):
    """Full checkout tool, including the optional recorder and lab demo."""
    blob = entry.read_bytes() if zipfile.is_zipfile(entry) else _archive(files(entry.parent))
    return _publish(directory, blob)


def _plugin_files(source):
    yield "LICENSE", (source / "LICENSE").read_bytes()
    for name in ("__init__.py", "inbox.py", "panel.py", "panel.js"):
        yield "contextpins/" + name, (source / name).read_bytes()
    yield "__main__.py", b"from contextpins.inbox import main\nraise SystemExit(main())\n"


def install_plugin_command(directory):
    """Build the note command directly from the installed plugin, offline."""
    source = Path(__file__).resolve().parent
    return _publish(directory, _archive(_plugin_files(source)), reuse=True)


def _undo_creation(path, original, data=None):
    """Leave replacements, edits and nonempty directories alone."""
    with suppress(OSError):
        current = path.lstat()
        if not os.path.samestat(current, original):
            return
        if data is None:
            path.rmdir()
        elif current.st_size == len(data) and path.read_bytes() == data:
            path.unlink()


def install_skill(root, entry):
    try:
        if zipfile.is_zipfile(entry):
            with zipfile.ZipFile(entry) as archive:
                payload = {name: archive.read("skill/" + name) for name in SKILL}
        else:
            source = entry.parent / "skills/contextpins"
            payload = {name: (source / name).read_bytes() for name in SKILL}
    except (FileNotFoundError, KeyError, zipfile.BadZipFile) as exc:
        raise ValueError(f"Missing or damaged skill files. Use a clean release. {exc}") from exc

    shared = (root / ".agents", root / ".agents/skills")
    target = shared[-1] / "contextpins"
    with ExitStack() as undo:
        for folder in (*shared, target, target / "agents"):
            try:
                folder.mkdir()
            except FileExistsError:
                if folder.is_symlink():
                    raise ValueError(f"Refusing to install through the symlink {folder}") from None
                if folder not in shared or not folder.is_dir():
                    raise
            else:
                undo.callback(_undo_creation, folder, folder.lstat())
        # Publish SKILL.md last so discovery cannot observe missing metadata.
        for name in reversed(SKILL):
            path, data = target / name, payload[name]
            with path.open("xb", buffering=0) as out:
                written = 0
                try:
                    written = out.write(data)
                finally:
                    undo.callback(_undo_creation, path, os.fstat(out.fileno()), data[:written])
                if written != len(data):
                    raise OSError(f"Incomplete write to {path}")
        undo.pop_all()
    return target


def main():
    import argparse
    import shlex
    import sys

    parser = argparse.ArgumentParser(description="Install the local ContextPins note command.")
    parser.add_argument("directory", nargs="?", type=Path, default=Path.home() / ".local/bin")
    args = parser.parse_args()
    if sys.version_info < (3, 9) or sys.platform not in ("darwin", "linux"):
        parser.error("Use Python 3.9 or later on macOS or Linux.")
    try:
        import sqlite3  # noqa: F401
        import zlib  # noqa: F401
    except ImportError:
        parser.error("Use a Python build with SQLite and zlib.")
    try:
        target = install_plugin_command(args.directory.expanduser().absolute())
    except FileExistsError as exc:
        parser.error(f"Already exists. Left untouched  {exc.filename!r}")
    except OSError as exc:
        parser.error(f"Could not install the command. {exc}")
    print(f"ContextPins is ready at {target}")
    print(f"In the task folder, run {shlex.quote(str(target))} --list")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
