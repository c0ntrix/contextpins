#!/usr/bin/env python3
"""Offline acceptance checks for 'contextpins recheck ID' on macOS/POSIX.

Run with python3 -IB lab/independent/recheck_pty.py from the workspace.
Supply --binary FILE to exercise an already installed zipapp instead.
No ContextPins imports, sockets, Codex, Git, existing HOME or project files.
"""

import argparse
import errno
import json
import os
import select
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[2]
BINARY = None
PYTHON = [sys.executable, "-IB", "-X", "utf8"]
TEST = "test_basket.Basket.test_total"
FIXTURE = "amount 2019.txt"
WATCH = "discount rate.txt"
TESTFILE = "test_basket.py"
MODULE = """from pathlib import Path
import unittest

def log(event):
    with (Path.home() / "observe.txt").open("a") as out:
        print(event, Path.cwd().resolve(), file=out)

log("import")
import basket

class Basket(unittest.TestCase):
    def test_total(self):
        log("total")
        self.assertEqual(basket.total(int(Path("amount 2019.txt").read_text())), 42)

    def test_neighbor(self):
        log("neighbor")
        self.fail("Only test_total was selected.")
"""
IMPL = """from pathlib import Path

def total(amount):
    return amount - int(Path("discount rate.txt").read_text()) + 0
"""


def environment(home, base):
    return {
        "HOME": str(home),
        "CODEX_HOME": str(home / ".codex"),
        "TMPDIR": str(base),
        "PATH": os.defpath,
        "LC_ALL": "C",
    }


def replace_bytes(path, old, new):
    """Make content changes invisible to size and mtime shortcuts."""
    stat = path.stat()
    original = path.read_bytes()
    if old not in original or len(old) != len(new):
        raise ValueError("Invalid fixture change")
    path.write_bytes(original.replace(old, new))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    if (path.stat().st_size, path.stat().st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
        raise AssertionError("Fixture metadata changed")


class Recheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bundle = tempfile.TemporaryDirectory(prefix="recheck-app-")
        cls.addClassCleanup(bundle.cleanup)
        base = Path(bundle.name).resolve()
        cls.zipapp = base / "bin/contextpins"
        if BINARY:
            cls.zipapp.parent.mkdir()
            shutil.copyfile(BINARY, cls.zipapp)
        else:
            subprocess.run(
                [*PYTHON, CHECKOUT / "run", "install", cls.zipapp.parent],
                cwd=base,
                env=environment(base, base),
                timeout=15,
                check=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
            )
        helptext = subprocess.check_output(
            [*PYTHON, cls.zipapp, "--help-all"],
            cwd=base,
            env=environment(base, base),
            encoding="utf-8",
            timeout=15,
        )
        cls.has_recheck = "recheck" in helptext

    def setUp(self):
        if not self.has_recheck and not self._testMethodName.startswith("test_0"):
            self.skipTest("recheck is not yet available")
        scratch = tempfile.TemporaryDirectory(prefix="recheck-case-")
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        self.home = self.base / "clean home"
        self.root = self.base / "only this project"
        self.home.mkdir(mode=0o700)
        self.root.mkdir()
        (self.home / "bin").mkdir()
        binary = self.home / "bin/contextpins"
        shutil.copyfile(self.zipapp, binary)
        binary.chmod(0o755)
        self.cli = [*PYTHON, binary]
        self.env = environment(self.home, self.base)
        self.state = self.home / ".local/state/contextpins"
        self.events = self.home / "observe.txt"
        self.expected = [f"import {self.root}", f"total {self.root}"]
        (self.root / TESTFILE).write_text(MODULE)
        (self.root / "basket.py").write_text(IMPL)
        (self.root / WATCH).write_text("1\n")
        (self.root / FIXTURE).write_text("43\n")

    def call(self, *args, cwd=None, stdin="", ok=True, env=None):
        result = subprocess.run(
            [*self.cli, *args],
            cwd=cwd or self.root,
            env=env or self.env,
            timeout=15,
            capture_output=True,
            input=stdin,
            encoding="utf-8",
        )
        if ok is not None:
            self.assertEqual(result.returncode == 0, ok, f"{args}: {result.stdout}{result.stderr}")
        return result.stdout

    def log(self):
        return self.events.read_text().splitlines() if self.events.exists() else []

    def status(self, *args, **kwargs):
        return json.loads(self.call("status", *args, "--json", **kwargs))

    def one(self):
        (row,) = self.status(self.short)
        self.assertEqual(row["id"], self.uid)
        return row

    def note(self, *, pinned=True, record=True):
        args = ["paste", "--fixture", FIXTURE, "--watch", "basket.py", "--watch", WATCH]
        if pinned:
            args += ["--test", TEST]
        paste = self.call(*args, stdin="Keep archived basket totals correct.\n")
        # Never pass generated text to the shell.
        tokens = shlex.split(paste.strip().splitlines()[-1])
        self.assertEqual(tokens[:4], ["python3", "-I", "$HOME/bin/contextpins", "record"])
        self.assertEqual(tokens[5], TEST if pinned else "TEST_ID")
        tokens[5] = TEST
        self.uid, self.short = tokens[4], tokens[4][:8]
        self.receipt = self.root / ".contextpins" / (self.uid + ".json")
        self.assertEqual(self.log(), [], "paste imported the project")
        if record:
            self.call(*tokens[3:])
            self.assertEqual(self.log(), self.expected)
            self.events.unlink()
            self.assertEqual(self.one()["check"]["state"], "pass")
        self.assertEqual(self.log(), [], "status imported the project")

    def snapshot(self):
        """Detect receipt changes, including rewrites with identical bytes."""
        return {
            p.relative_to(self.root): (p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes())
            for p in (self.root / ".contextpins").rglob("*")
            if p.is_file()
        }

    def terminal(self, *args, answer=b"y\n", cwd=None, preview=True, before=None):
        """Wait for an interactive preview, inspect side effects, then type."""
        master, slave = os.openpty()
        try:
            proc = subprocess.Popen(
                [*self.cli, *args],
                cwd=cwd or self.root,
                env=self.env,
                stdin=slave,
                stdout=slave,
                stderr=slave,
            )
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(slave)
        output = bytearray()
        deadline = time.monotonic() + 15
        sent = False
        try:
            while time.monotonic() < deadline:
                if select.select([master], [], [], 0.2)[0]:
                    try:
                        chunk = os.read(master, 16384)
                    except OSError as exc:
                        if exc.errno == errno.EIO:
                            break
                        raise
                    if not chunk:
                        break
                    output.extend(chunk)
                elif proc.poll() is not None:
                    break
                elif output and not sent:
                    text = output.decode("utf-8", "replace")
                    self.assertEqual(self.log(), [], "Project ran before any terminal input")
                    if preview:
                        for marker in (str(self.root), TEST, "basket.py", WATCH, FIXTURE):
                            self.assertIn(marker, text, f"Incomplete preview before consent: {text}")
                    if before:
                        before()
                    os.write(master, answer)
                    sent = True
            else:
                self.fail(f"PTY timed out for {args!r}: {output!r}")
            code = proc.wait(timeout=3)
            text = output.decode("utf-8", "replace")
            if preview:
                self.assertTrue(sent, f"No interactive preview: {text}")
            self.assertGreaterEqual(code, 0, text)
            return code, text
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            os.close(master)

    def refuse(self, key=None, *, cwd=None):
        code, text = self.terminal("recheck", key or self.short, cwd=cwd, preview=False)
        self.assertNotEqual(code, 0, text)
        self.assertEqual(self.log(), [], text)

    def run_confirmed(self, expected):
        before = self.one()
        files = self.snapshot()
        code, text = self.terminal("recheck", self.short)
        self.assertEqual(self.log(), self.expected, text)
        self.events.unlink()
        self.assertEqual(code == 0, expected == "pass", text)
        after = self.one()
        local = after.pop("local_check")
        before.pop("local_check")
        self.assertEqual(before, after, "Original note or delivery changed")
        self.assertEqual(self.snapshot(), files, "Project receipts changed")
        self.assertEqual(self.log(), [], "Reading status ran the test again")
        self.assertIsInstance(local, dict)
        self.assertEqual(local["state"], expected)
        self.assertEqual(local["test"], TEST)
        self.assertEqual(sorted(local["watches"]), sorted(["basket.py", WATCH, FIXTURE]))
        return local

    def test_00_fixture_and_pty_on_baseline(self):
        self.note()
        self.assertEqual(self.one()["delivery"], "manual")
        self.assertTrue(self.receipt.is_file())
        replace_bytes(self.root / "basket.py", b"+ 0", b"+ 1")
        self.assertEqual(self.one()["check"]["state"], "stale")
        code, text = self.terminal("paste", preview=False, answer=b"Another note.\n")
        self.assertEqual(code, 0, text)
        self.assertEqual(len(self.status()), 2)
        self.assertEqual(self.log(), [])

    def test_01_interface(self):
        self.note()
        self.assertTrue(self.has_recheck, "CLI help has no recheck subcommand")
        self.assertIsNone(self.one()["local_check"])

    def test_confirmation_is_required(self):
        self.note()
        baseline, files = self.one(), self.snapshot()
        self.call("recheck", self.short, stdin="y\n", ok=False)
        self.call("recheck", self.short, "--yes", stdin="y\n", ok=False)
        self.assertEqual(self.log(), [])
        for answer in (b"n\n", b"\n", b"\x04"):
            with self.subTest(answer=answer):
                self.terminal("recheck", self.short, answer=answer)
                self.assertEqual(self.log(), [])
                self.assertEqual(self.one(), baseline)
                self.assertEqual(self.snapshot(), files)

    def test_redirected_input_or_output_cannot_confirm(self):
        self.note()
        baseline, files = self.one(), self.snapshot()
        for redirected in ("stdin", "stdout"):
            with self.subTest(redirected=redirected):
                master, slave = os.openpty()
                try:
                    if redirected == "stdin":
                        streams = {"input": b"y\n", "stdout": slave}
                    else:
                        streams = {"stdin": slave, "stdout": subprocess.PIPE}
                        os.write(master, b"y\n")
                    result = subprocess.run(
                        [*self.cli, "recheck", self.short],
                        cwd=self.root,
                        env=self.env,
                        timeout=10,
                        stderr=slave,
                        **streams,
                    )
                finally:
                    os.close(slave)
                    os.close(master)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.log(), [])
                self.assertEqual(self.one(), baseline)
                self.assertEqual(self.snapshot(), files)

    def test_changed_implementation_fail_repair_refresh_and_forget(self):
        self.note()
        replace_bytes(self.root / "basket.py", b"+ 0", b"+ 1")
        self.assertEqual(self.one()["check"]["state"], "stale")
        self.run_confirmed("fail")
        replace_bytes(self.root / WATCH, b"1", b"2")
        self.run_confirmed("pass")
        self.assertEqual(self.one()["check"]["state"], "stale")
        self.assertIn("PASS", self.call("status", self.short).upper())
        replace_bytes(self.root / WATCH, b"2", b"3")
        self.assertEqual(self.one()["local_check"]["state"], "stale")
        self.assertEqual(self.log(), [])
        for p in (self.state, *self.state.rglob("*")):
            self.assertFalse(p.is_symlink())
            self.assertEqual(p.stat().st_mode & 0o077, 0, f"Not private: {p.name}")
        second_home = self.base / "fresh"
        second_home.mkdir(mode=0o700)
        self.assertEqual(self.status(env=environment(second_home, self.base)), [])
        self.call("forget", self.short, "--yes")
        self.assertFalse(self.receipt.exists())
        self.assertEqual(self.status(), [])
        self.refuse()
        # Check live data only. SQLite does not guarantee forensic erasure.
        for p in self.state.rglob("*"):
            self.assertNotIn(self.uid, p.name)
            if p.suffix == ".sqlite3":
                db = sqlite3.connect(str(p))
                try:
                    self.assertNotIn(self.uid, "\n".join(db.iterdump()))
                finally:
                    db.close()
            elif p.is_file():
                self.assertNotIn(self.uid.encode(), p.read_bytes())

    def test_unchanged_unpinned_selection_and_changed_test(self):
        self.note(pinned=False)
        self.run_confirmed("pass")
        replace_bytes(self.root / TESTFILE, b"42)", b"43)")
        self.assertEqual(self.one()["local_check"]["state"], "stale")
        old, files = self.one(), self.snapshot()
        self.refuse()
        self.assertEqual(self.one(), old)
        self.assertEqual(self.snapshot(), files)

    def test_pinned_input_and_test_rejected_even_with_matching_metadata(self):
        self.note()
        files = self.snapshot()
        for filename, old, new in ((FIXTURE, b"43", b"44"), (TESTFILE, b"42)", b"43)")):
            with self.subTest(filename=filename):
                path = self.root / filename
                replace_bytes(path, old, new)
                self.assertEqual(self.one()["check"]["state"], "stale")
                self.refuse()
                path.unlink()
                self.refuse()
                self.assertIsNone(self.one()["local_check"])
                self.assertEqual(self.snapshot(), files)
                path.write_text(MODULE if filename == TESTFILE else "43\n")
                self.assertEqual(self.one()["check"]["state"], "pass")

    def test_changed_during_confirmation(self):
        self.note()
        files = self.snapshot()
        for filename, old, new in ((TESTFILE, b"42)", b"43)"), (FIXTURE, b"43", b"49")):
            with self.subTest(filename=filename):
                path = self.root / filename
                code, text = self.terminal(
                    "recheck",
                    self.short,
                    before=lambda path=path, old=old, new=new: replace_bytes(path, old, new),
                )
                self.assertNotEqual(code, 0, text)
                self.assertEqual(self.log(), [], text)
                self.assertIsNone(self.one()["local_check"])
                self.assertEqual(self.snapshot(), files)
                replace_bytes(path, new, old)

    def test_forgotten_during_confirmation(self):
        self.note()

        def forget():
            self.call("forget", self.short, "--yes")
            self.assertEqual(self.status(), [])
            self.assertFalse(self.receipt.exists())

        code, text = self.terminal("recheck", self.short, before=forget)
        self.assertNotEqual(code, 0, text)
        self.assertEqual(self.log(), [], text)
        self.assertEqual(self.status(), [])
        self.assertFalse(self.receipt.exists())
        self.refuse()

    def test_ambiguous_missing_and_invalid_ids(self):
        self.note()
        self.refuse("0" * 8 if self.short != "00000000" else "1" * 8)
        self.refuse(self.short[:3])
        self.call("paste", "Independent alternate note.")
        second = next(item["id"] for item in self.status() if item["id"] != self.uid)
        # Fixture setup only. Avoid tens of thousands of CLI calls for a random collision.
        db = sqlite3.connect(str(self.state / "notes.sqlite3"))
        try:
            with db:
                db.execute("UPDATE notes SET id = ? WHERE id = ?", (self.short + second[8:], second))
        finally:
            db.close()
        rows = self.status()
        self.assertEqual([x["id"][:8] for x in rows], [self.short] * 2)
        self.call("status", self.short, "--json", ok=False)
        self.refuse()
        self.assertEqual(self.status(), rows)

    def test_copied_and_replaced_projects(self):
        self.note()
        original = self.one()
        files = self.snapshot()
        clone = self.base / "copy"
        shutil.copytree(self.root, clone)
        self.assertEqual(self.status(cwd=clone), [])
        self.refuse(cwd=clone)
        saved = self.base / "moved"

        def swap():
            self.root.rename(saved)
            clone.rename(self.root)

        code, text = self.terminal("recheck", self.short, before=swap)
        self.assertNotEqual(code, 0, text)
        self.assertEqual(self.log(), [], text)
        self.assertEqual(self.status(), [])
        self.refuse()
        self.refuse(cwd=saved)
        self.root.rename(clone)
        saved.rename(self.root)
        self.assertEqual(self.one(), original)
        self.assertEqual(self.snapshot(), files)

    def test_no_recorded_method(self):
        self.note(pinned=False, record=False)
        self.refuse()
        self.assertIsNone(self.one()["local_check"])
        self.assertFalse(self.receipt.exists())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--checkout", type=Path, default=CHECKOUT)
    options, rest = parser.parse_known_args()
    CHECKOUT = options.checkout.resolve()
    BINARY = options.binary.resolve() if options.binary else None
    unittest.main(argv=[sys.argv[0], *rest], verbosity=2)
