#!/usr/bin/env python3
"""Replay the CSV example offline, using the installed CLI in a temporary project."""

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

FIXTURE = "archive-2019.csv"
DATA = b"\xef\xbb\xbfsale;7,25\r\n"  # UTF-8 byte order mark, a sale and a Windows line ending
NOTE = "Keep archive-2019.csv working too. 7,25 should import as 725 cents."
ORIGINAL = "test_jsonl.New.test_rows"
SAMPLE = "test_csv.Old.test_sample"
ARCHIVE = "test_csv.Old.test_archive"
WEAK = "test_csv.Old.test_weak"
BOM_LINE = '    text = text.removeprefix("\\ufeff")\n'
JSON_LINES = """    if text.lstrip().startswith("{"):
        return [json.loads(line)["cents"] for line in text.splitlines() if line.strip()]

"""

IMPORTER = r'''"""Small sales importer. Each record contributes one integer amount in cents."""

import csv
import json
from decimal import Decimal


def import_rows(text):
    text = text.removeprefix("\ufeff")
    if text.lstrip().startswith("{"):
        return [json.loads(line)["cents"] for line in text.splitlines() if line.strip()]

    rows = csv.reader(text.splitlines(), delimiter=";")
    return [
        int(Decimal(row[1].replace(",", ".")) * 100)
        for row in rows
        if row and row[0] == "sale"
    ]
'''

CSV_TESTS = r"""import unittest
from pathlib import Path

from importer import import_rows


class Old(unittest.TestCase):
    def test_sample(self):
        self.assertEqual(import_rows("sale;7,25\n"), [725])

    def test_archive(self):
        text = Path("archive-2019.csv").read_text(encoding="utf-8")
        self.assertEqual(import_rows(text), [725])

    def test_weak(self):
        with open("archive-2019.csv", encoding="utf-8"):
            pass
        self.assertEqual(import_rows("sale;7,25\n"), [725])
"""

JSON_TEST = r"""import unittest

from importer import import_rows


class New(unittest.TestCase):
    def test_rows(self):
        text = '{"cents": 310}\n{"cents": 990}\n'
        self.assertEqual(import_rows(text), [310, 990])
"""


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def replay(source, work):
    home = work / "home"
    project = work / "sales"
    project.mkdir()
    home.mkdir()
    env = {
        "HOME": str(home),
        "CODEX_HOME": str(home / ".codex"),
        "TMPDIR": str(work),
        "PATH": os.defpath,
        "LC_ALL": "C",
    }
    # The source launcher normally starts in isolated mode. Add -B so installing
    # cannot write bytecode to the checkout. Use this interpreter throughout.
    python = [sys.executable, "-B", "-X", "utf8"]
    cli = [*python, "-I", home / "bin/contextpins"]
    importer = project / "importer.py"
    archive = project / FIXTURE

    def run(*args, expected=0, stdin=""):
        result = subprocess.run(
            args, cwd=project, env=env, input=stdin, encoding="utf-8", capture_output=True, timeout=75
        )
        check(
            result.returncode == expected,
            f"Unexpected exit {result.returncode}\n{result.stdout}{result.stderr}",
        )
        return result

    def unit(name, *, passed=True):
        result = run(*python, "-s", "-m", "unittest", "-v", name, expected=0 if passed else 1)
        outcome = "OK" if passed else "FAILED (failures=1)"
        check("Ran 1 test" in result.stderr and outcome in result.stderr, result.stderr)
        print("  " + result.stderr.splitlines()[0] + ("" if passed else "  (expected)"))

    def status(expected, name=None, changed=None):
        output = run(*cli, "status").stdout
        (note,) = json.loads(run(*cli, "status", "--json").stdout)
        result = note["check"]
        check(note["delivery"] == "manual" and note["fixtures"] == [FIXTURE], "Unexpected note.")
        check(result["state"] == expected and result["test"] == name, output)
        check(result.get("changed_or_missing") == changed, output)
        if name:
            check(note["selection"] == "unpinned" and output.count("(unpinned)") == 2, output)
            check(sorted(result["watches"]) == sorted([FIXTURE, "importer.py"]), output)
        for line in output.splitlines():
            if line.startswith(("  Pinned input", "  " + expected.upper(), "  test_", "  Watched")):
                print(line)
        return note["id"]

    def record(name, expected):
        # Keep the generated ID, project key and fixture digest. Never evaluate shell text.
        args = shlex.split(template.replace("TEST_ID", name).replace("SOURCE_FILE", "importer.py"))
        check(
            args[:6] == ["python3", "-I", "$HOME/bin/contextpins", "record", uid, name], "Bad command."
        )
        check(
            "--watch=importer.py" in args and any(a.startswith("--project-key=") for a in args),
            "Bad watch or project.",
        )
        check("--fixture-check=" + hashlib.sha256(DATA).hexdigest() + ":" + FIXTURE in args, "Bad pin.")
        run(*cli, *args[3:], expected=0 if expected == "pass" else 1)
        check(status(expected, name) == uid, "The note changed.")

    run(*python, "-I", source / "run", "install", home / "bin")
    archive.write_bytes(DATA)
    (project / "test_csv.py").write_text(CSV_TESTS, encoding="utf-8")
    (project / "test_jsonl.py").write_text(JSON_TEST, encoding="utf-8")
    importer.write_text(IMPORTER.replace("import json\n", "").replace(JSON_LINES, ""), encoding="utf-8")

    print("Start with CSV support. Add JSON Lines and rerun its test.")
    unit(ARCHIVE)
    unit(ORIGINAL, passed=False)
    importer.write_text(IMPORTER, encoding="utf-8")
    unit(ORIGINAL)

    print("\n$ contextpins paste --fixture " + FIXTURE)
    paste = run(*cli, "paste", "--fixture", FIXTURE, stdin=NOTE + "\n")
    print(next(line for line in paste.stdout.splitlines() if line.startswith("Manual paste only.")))
    print("Context › " + NOTE)
    template = paste.stdout.splitlines()[-1]
    uid = status("open")

    print("\nThe sample passes without opening the archive.")
    unit(SAMPLE)
    record(SAMPLE, "open")

    print("\nRead the archive, assert 725 cents and check JSON Lines separately.")
    record(ARCHIVE, "pass")
    unit(ORIGINAL)

    print("\nRemove handling for the archive's byte order mark. Check the saved result.")
    importer.write_text(IMPORTER.replace(BOM_LINE, ""), encoding="utf-8")
    status("stale", ARCHIVE, ["importer.py"])
    unit(ORIGINAL)
    unit(SAMPLE)
    unit(ARCHIVE, passed=False)

    print("\nA weak test opens the file and ignores it. Compare the real assertion.")
    record(WEAK, "pass")
    record(ARCHIVE, "fail")

    print("\nRepair the importer and rerun the archive test.")
    importer.write_text(IMPORTER, encoding="utf-8")
    record(ARCHIVE, "pass")

    print("\nChange 7,25 to 7,26 with the same size and modification time. Try the old pin.")
    before = archive.stat()
    archive.write_bytes(DATA.replace(b"7,25", b"7,26"))
    os.utime(archive, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = archive.stat()
    check(
        (after.st_mtime_ns, after.st_size) == (before.st_mtime_ns, before.st_size), "Metadata changed."
    )
    status("stale", ARCHIVE, [FIXTURE])
    record(ARCHIVE, "stale")

    print("\nRestore the original bytes and check both goals again.")
    archive.write_bytes(DATA)
    record(ARCHIVE, "pass")
    unit(ORIGINAL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "checkout",
        nargs="?",
        type=Path,
        default=Path(__file__).resolve().parents[2],
        help="trusted ContextPins checkout, defaults to this repository",
    )
    source = parser.parse_args().checkout.resolve()
    if not (source / "run").is_file() or not (source / "contextpins/cli.py").is_file():
        parser.error("Provide the path to your ContextPins checkout.")
    with tempfile.TemporaryDirectory(prefix="contextpins-story-") as tmp:
        replay(source, Path(tmp).resolve())
    print("\nVerified all expected outcomes. Temporary project removed.")


if __name__ == "__main__":
    main()
