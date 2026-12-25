"""Public commands in a new directory, without a model, account or real session."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from contextpins import cli, evidence, session
from contextpins.notes import Book, deliver, normalize, report
from contextpins.transport import Client, Target, Unavailable, _identity
from tests.test_notes import Fake

ENTRY = Path(__file__).resolve().parents[1] / "run"


class Commands(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name).resolve()
        self.root = self.temp / "Repo with space"
        self.root.mkdir()
        self.state = self.temp / "private"
        self.home = self.temp / "home"
        self.home.mkdir()
        self.env = dict(
            PATH="/usr/bin:/bin", HOME=str(self.home), CONTEXTPINS_HOME=str(self.state), LANG="en_US.UTF-8"
        )
        self.target = Target(
            str(self.root), _identity(self.root), "socket", "server", str(uuid4()), str(uuid4()), 123
        )
        self.pin = evidence.make_pin(self.root, None, [])

    def invoke(self, *args, exit=0, entry=ENTRY, root=None):
        proc = subprocess.run(
            [sys.executable, "-IB", str(entry), *args],
            cwd=root or self.root,
            env=self.env,
            input="",
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, exit, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        return proc.stdout + proc.stderr

    def test_empty_status_no_writes_and_no_job(self):
        self.assertEqual(json.loads(self.invoke("status", "--json")), [])
        self.assertFalse(self.state.exists())
        self.assertEqual(json.loads(self.invoke("targets", "--json")), [])
        self.assertIn("No eligible", self.invoke("note", exit=2))
        self.invoke("targets", "--socket", "", exit=2)
        self.assertFalse(self.state.exists())
        self.assertFalse(list(self.home.iterdir()))

    def test_repeatable_install_does_not_overwrite(self):
        one, two = self.temp / "my tools", self.temp / "elsewhere"
        self.invoke("install", str(one))
        binary = one / "contextpins"
        self.assertTrue(binary.stat().st_mode & stat.S_IXUSR)
        self.invoke("install", str(two), entry=binary)
        self.assertEqual(binary.read_bytes(), (two / binary.name).read_bytes())
        self.assertIn("Left untouched", self.invoke("install", str(two), exit=2))
        self.invoke("install-skill", entry=binary)
        skill = self.root / ".agents/skills/contextpins/SKILL.md"
        self.assertEqual(skill.read_bytes(), (ENTRY.parent / "skills/contextpins/SKILL.md").read_bytes())
        skill.write_text("custom")
        self.invoke("install-skill", exit=2)
        self.assertEqual(skill.read_text(), "custom")
        self.assertFalse(list(self.home.iterdir()))

    def test_foreign_skill_path(self):
        (self.root / ".agents").symlink_to(self.home, target_is_directory=True)
        self.invoke("install-skill", exit=2)
        self.assertFalse(list(self.home.iterdir()))

    def test_manual_pin_fresh_change_forget(self):
        test = self.root / "example.py"
        test.write_text(
            "import unittest, codebase\nclass Test(unittest.TestCase):\n"
            "    def test_old(self): self.assertEqual(codebase.data, 1)\n"
        )
        src = self.root / "codebase.py"
        src.write_text("data = 1\n")
        tid = "example.Test.test_old"
        self.invoke("paste", "--test", tid, "--watch", src.name, "Old data still works.")
        (item,) = json.loads(self.invoke("status", "--json"))
        uid = item["id"]
        self.assertEqual(item["delivery"], "manual")
        self.assertEqual(item["check"]["state"], "open")
        self.assertEqual(json.loads(self.invoke("status", "--json", root=self.temp)), [])
        self.invoke("send", uid, exit=2)
        self.invoke("withdraw", uid, exit=2)
        self.invoke("record", uid, tid, "--watch", src.name)
        self.assertIn("PASS ", self.invoke("status", uid[:8]))
        src.write_text("data = 2\n")
        self.assertIn("STALE ", self.invoke("status"))
        self.invoke("record", uid, tid, "--watch", src.name, exit=1)
        self.assertIn("FAIL ", self.invoke("status"))
        self.invoke("forget", uid[:8], "--yes")
        self.assertFalse(list((self.root / ".contextpins").glob("*.json")))
        self.assertEqual(json.loads(self.invoke("status", "--json")), [])

    def test_invalid_receipt_can_remove_local_text(self):
        self.invoke("paste", "keep this")
        (item,) = json.loads(self.invoke("status", "--json"))
        path = self.root / ".contextpins"
        path.mkdir()
        foreign = path / (item["id"] + ".json")
        foreign.write_text("foreign")
        self.assertIn("INVALID", self.invoke("status"))
        self.assertIn("manually", self.invoke("forget", item["id"], "--yes", exit=2))
        self.assertTrue(foreign.exists())
        self.assertEqual(json.loads(self.invoke("status", "--json")), [])

    def test_empty_id_never_selects_latest(self):
        with Book(self.state) as book:
            for note in ("First", "Second"):
                book.create(self.root, self.target, note, self.pin)
            for args in (["send", ""], ["forget", "", "--yes"], ["withdraw", ""], ["status", ""]):
                self.assertIn("note ID", self.invoke(*args, exit=2))
            self.assertEqual(len(book.items(self.root)), 2)
            self.assertTrue(all(i["state"] == "draft" for i in book.items(self.root)))
        with self.assertRaises(ValueError):
            cli._choose([self.target], "")
        with patch("sys.stdin.isatty", return_value=False), self.assertRaises(ValueError):
            cli._choose([self.target], None)

    def test_folders_and_aliases(self):
        with Book(self.state) as book:
            row, _ = book.create(self.root, self.target, "Legacy", self.pin)
            alias, new = book.create(
                self.root, replace(self.target, socket="alias"), "Legacy", self.pin
            )
            self.assertFalse(new)
            self.assertEqual(alias["id"], row["id"])
            other = self.temp / "original"
            self.root.rename(other)
            shutil.copytree(other, self.root)
            self.assertEqual(book.items(self.root), [])
            with self.assertRaises(ValueError):
                book.discard(row, purge=True)
            with self.assertRaises(ValueError):
                report(row)
            with self.assertRaises(ValueError):
                book.create(self.root, self.target, "note", self.pin)

    def test_forget_must_not_erase_send_claim(self):
        with Book(self.state) as book, Book(self.state) as other:
            row, _ = book.create(self.root, self.target, "Legacy", self.pin)
            fake = Fake(self.target)

            def on_send(*args):
                (current,) = other.items(self.root)
                self.assertEqual(current["state"], "unknown")
                with self.assertRaisesRegex(ValueError, "in progress"):
                    other.discard(current, purge=True)

            fake.steer = on_send
            self.assertEqual(deliver(book, row, ENTRY, fake)["state"], "accepted")

    def test_saved_draft_is_not_a_completed_send(self):
        cwd = Path.cwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.root)
        with (
            patch.dict(os.environ, self.env),
            patch.object(session, "discover", return_value=[self.target]),
            patch.object(cli, "deliver") as send,
            redirect_stdout(StringIO()),
        ):
            args = ["note", "--target", self.target.key, "Legacy"]
            self.assertEqual(cli.run(cli._parser().parse_args([*args, "--draft"]), ENTRY), 0)
            self.assertEqual(cli.run(cli._parser().parse_args(args), ENTRY), 2)
            send.assert_not_called()

    def test_stale_auto_socket_requires_deliberate_choice(self):
        with patch.object(session, "discover") as scan, patch.object(cli, "deliver") as send:

            def incomplete(*args, skipped):
                skipped.append("gone")
                return [self.target]

            scan.side_effect = incomplete
            with self.assertRaisesRegex(ValueError, "--target"), patch("sys.stderr", StringIO()):
                cli.run(cli._parser().parse_args(["note"]), ENTRY)
            send.assert_not_called()

    def test_invalid_response_shapes(self):
        client = Client("test")
        for raw in ({}, {"data": None}, {"data": [None]}):
            with patch.object(client, "read", return_value=raw), self.assertRaises(Unavailable):
                client.discover(self.root)
        with (
            patch.object(client, "read", return_value={"thread": None}),
            self.assertRaises(Unavailable),
        ):
            client.target(self.root, self.target.thread)

    def test_unicode_examples_and_controls(self):
        text = "Keep 'e\u0301.csv' distinct from 'é.csv'"
        self.assertEqual(normalize(text), text)
        for t in ("\rname", "a\n", "\t", "a\x7f"):
            with self.assertRaises(ValueError):
                normalize(t)
