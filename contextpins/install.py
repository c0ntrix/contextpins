"""Build an offline executable reproducibly or install a standalone project skill."""

import errno
import hashlib
import io
import os
import tempfile
import zipfile
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path

WHEEL = "websockets-15.0.1-py3-none-any.whl"
EXPECTED = "f7a866fbc1e97b5c617ee4116daaa09b722101d4a3c170c787450ba409f9736f"
SKILL = ("SKILL.md", "agents/openai.yaml")

# Exact bytes of published note commands. Never identify an executable
# by running it or trusting a version string inside an unknown archive.
PREVIOUS_COMMANDS = {
    "c97b58971e87eddef87477a1d42b4854e0049545c312e5f0b81a10b29f17cd83",  # 0.2.0-beta.1
    "53ef3862a1999a6da71d1360bb147ec6bf4e37eaf35c767525a62335cf4d7b42",  # 0.2.0-beta.2
    "752811bbd9d053884ee4689c587df87a6b6b99f1f1a83b9484dd45415070bb5e",  # 0.2.0-beta.3
    "36b31696d488d3dbf6d9614a1091983a27dcf061d521c93984fc1b85fcdd5acc",  # 0.2.0-beta.4
    "08d5fa9c6eb7eb268ddbef31366b0b1a17def4659fad1777b47b5e9c793ab18f",  # 0.2.0-beta.5
    "766345eef6086741c7866a0b2657b3c4f156a3c3914622965c5710fb7d5ebf3a",  # 0.2.0-beta.6
}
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


def _archive(entries, *, compression=zipfile.ZIP_DEFLATED):
    tmp = io.BytesIO()
    tmp.write(b"#!/usr/bin/env -S python3 -ISB\n")
    with zipfile.ZipFile(tmp, "w") as archive:
        for name, blob in entries:
            info = zipfile.ZipInfo(name, (2026, 12, 25, 0, 0, 0))
            info.external_attr = 0o644 << 16
            archive.writestr(info, blob, compress_type=compression)
    return tmp.getvalue()


def _command(path):
    """Identify a bounded, owner-controlled file without following or executing it."""
    import stat

    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            return
        if not (info.st_mode & stat.S_IXUSR) or info.st_mode & 0o022 or info.st_size > 512 * 1024:
            return
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            current = os.fstat(f.fileno())
            if os.path.samestat(info, current) and current.st_mode == info.st_mode:
                data = f.read(info.st_size + 1)
                after = os.fstat(f.fileno())
                # Reading a new install can change its own access time.
                if (
                    len(data) == info.st_size
                    and after.st_size == info.st_size
                    and info.st_ctime_ns == after.st_ctime_ns
                    and info.st_mtime_ns == after.st_mtime_ns
                ):
                    return info.st_dev, info.st_ino, data
    except OSError:
        return


@contextmanager
def _locked_bin(directory, *, note_command):
    """Keep note commands updatable and serialize installers through staging cleanup."""
    import fcntl

    hint = "Pass install.py a separate bin directory you own that others cannot write to."
    flags = os.O_RDONLY | os.O_DIRECTORY
    if note_command:
        flags |= os.O_NOFOLLOW
    try:
        directory.mkdir(mode=0o755, exist_ok=True, parents=True)
        fd = os.open(directory, flags)
    except OSError:
        if note_command and directory.is_symlink():
            raise OSError(f"{str(directory)!r} is a symlink. {hint}") from None
        raise
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if note_command:
            parent = os.fstat(fd)
            if parent.st_uid != os.getuid() or parent.st_mode & 0o022:
                raise OSError(f"{str(directory)!r} is shared or owned by another user. {hint}")
        yield
    finally:
        os.close(fd)


def _upgrade(staged, target, previous):
    """Keep the original. Never replace a file that appears during publication."""
    if _command(target) != previous:
        raise OSError("The command changed during the update. Check it before retrying.")
    backup = Path(tempfile.mkdtemp(dir=target.parent, prefix=".contextpins-previous-")) / target.name
    try:
        os.rename(target, backup)
        try:
            # Check the object we actually moved. A concurrent rename can
            # change which file the original path names after the first read.
            if _command(backup) != previous:
                raise OSError("The command changed during the update. Check it before retrying.")
            os.link(staged, target)
        except BaseException as error:
            try:
                os.link(backup, target, follow_symlinks=False)
                backup.unlink()
            except OSError:
                raise OSError(
                    f"Could not restore automatically. Check the backup at {backup}"
                ) from error
            raise
    finally:
        with suppress(OSError):
            backup.parent.rmdir()  # Only an empty rollback directory.
    print(f"Previous command kept at {backup}")


def _publish(directory, blob, *, note_command=False, update=False):
    """Publish a complete executable. Only an explicit update can move an old helper."""
    target = directory / "contextpins"
    with (
        _locked_bin(directory, note_command=note_command),
        tempfile.NamedTemporaryFile(dir=directory, prefix=".contextpins-") as stream,
    ):
        stream.write(blob)
        stream.flush()
        os.fchmod(stream.fileno(), 0o755)
        os.fsync(stream.fileno())
        try:
            os.link(stream.name, target)
        except FileExistsError:
            if note_command and (previous := _command(target)):
                if previous[2] == blob:
                    return target
                if update and hashlib.sha256(previous[2]).hexdigest() in PREVIOUS_COMMANDS:
                    _upgrade(stream.name, target, previous)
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


def install_plugin_command(directory, *, update=False):
    """Build the note command directly from the installed plugin, offline."""
    source = Path(__file__).resolve().parent
    # Store this small helper uncompressed so releases have identical bytes
    # across Python and zlib versions. The full recorder stays compressed.
    blob = _archive(_plugin_files(source), compression=zipfile.ZIP_STORED)
    return _publish(directory, blob, note_command=True, update=update)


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

    parser = argparse.ArgumentParser(
        description="Install the local ContextPins note command.", allow_abbrev=False
    )
    parser.add_argument("directory", nargs="?", type=Path, default=Path.home() / ".local/bin")
    parser.add_argument(
        "--update", action="store_true", help="back up a recognized older note command and update it"
    )
    args = parser.parse_args()
    if sys.version_info < (3, 9) or sys.platform not in ("darwin", "linux"):
        parser.error("Use Python 3.9 or later on macOS or Linux.")
    try:
        import sqlite3  # noqa: F401
    except ImportError:
        parser.error("Use a Python build with SQLite.")
    try:
        target = install_plugin_command(args.directory.expanduser().absolute(), update=args.update)
    except FileExistsError as exc:
        parser.error(f"Already exists. Left untouched  {exc.filename!r}")
    except OSError as exc:
        parser.error(f"Could not install the command. {exc}")
    print(f"ContextPins is ready at {target}")
    print(f"In the task folder, run {shlex.quote(str(target))} --list")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
