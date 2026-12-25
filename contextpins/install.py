"""Build an offline executable reproducibly or install a standalone project skill."""

import hashlib
import io
import os
import zipfile
from contextlib import ExitStack, suppress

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


def install(directory, entry):
    directory.mkdir(exist_ok=True, parents=True)
    target = directory / "contextpins"
    tmp = io.BytesIO()
    if zipfile.is_zipfile(entry):
        tmp.write(entry.read_bytes())
    else:
        tmp.write(b"#!/usr/bin/env -S python3 -I\n")
        with zipfile.ZipFile(tmp, "w") as archive:
            for name, blob in files(entry.parent):
                info = zipfile.ZipInfo(name, (2026, 12, 25, 0, 0, 0))
                info.external_attr = 0o644 << 16
                archive.writestr(info, blob, compress_type=zipfile.ZIP_DEFLATED)
    with target.open("xb") as stream:
        stream.write(tmp.getvalue())
        os.fchmod(stream.fileno(), 0o755)
    return target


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
