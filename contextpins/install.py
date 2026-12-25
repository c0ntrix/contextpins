"""Build an offline executable reproducibly or install a standalone project skill."""

import hashlib
import io
import os
import zipfile

WHEEL = "websockets-15.0.1-py3-none-any.whl"
EXPECTED = "f7a866fbc1e97b5c617ee4116daaa09b722101d4a3c170c787450ba409f9736f"
SKILL = ("SKILL.md", "agents/openai.yaml")


def files(source):
    yield "LICENSE", (source / "LICENSE").read_bytes()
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


def install_skill(root, entry):
    folder = root
    for part in (".agents", "skills"):
        folder /= part
        if folder.is_symlink():
            raise ValueError("Refusing to install through a symlink.")
        folder.mkdir(exist_ok=True)
    target = folder / "contextpins"
    target.mkdir()
    (target / "agents").mkdir()
    for name in SKILL:
        if zipfile.is_zipfile(entry):
            with zipfile.ZipFile(entry) as archive:
                data = archive.read("skill/" + name)
        else:
            data = (entry.parent / "skills/contextpins" / name).read_bytes()
        with (target / name).open("xb") as out:
            out.write(data)
    return target
