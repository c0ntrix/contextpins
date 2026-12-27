"""Public commands in a new directory, without a model, account or real session."""

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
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
            PATH="/usr/bin:/bin",
            HOME=str(self.home),
            CONTEXTPINS_HOME=str(self.state),
            LANG="en_US.UTF-8",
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

    def test_return_to_parallel_jobs_with_identical_notes(self):
        labels = ["invoices", "exports"]
        rows = []
        with Book(self.state) as book:
            for label in labels:
                target = replace(
                    self.target,
                    socket="0000000000000000-000000000001-" + label + ".sock",
                    turn=str(uuid4()),
                )
                row, _ = book.create(self.root, target, "Keep old CSV", self.pin)
                rows.append(row)
            deliver(book, rows[1], ENTRY, Fake(target))
        lines = self.invoke("status").splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith("Note ID"))
        self.assertIn("Local recheck", lines[start])
        self.assertEqual(lines[start + 1].split()[1:], ["[exports]", "accepted", "OPEN", "—"])
        self.assertEqual(lines[start + 2].split()[1:], ["[invoices]", "draft", "—", "—"])
        for label, row in zip(labels, rows):
            output = self.invoke("status", row["id"][:8])
            self.assertIn("[" + label + "]", output)
            self.assertNotIn("Note ID", output)

    def test_extended_ids_stay_usable_in_single_note_views(self):
        ids = ["abcdef12-" + str(i) + "234-4af1-8078-123456789abc" for i in (1, 2)]
        with Book(self.state) as book, patch("contextpins.notes.uuid4", side_effect=ids):
            rows = [book.create(self.root, self.target, uid, self.pin)[0] for uid in ids]
            for row, uid in zip(rows, ids):
                self.assertEqual(book.short_id(row), uid[:10])
        self.invoke("status", "abcdef12", exit=2)
        summary = self.invoke("status")
        for uid in ids:
            action = "contextpins withdraw " + uid[:10]
            self.assertIn(action, summary)
            self.assertIn(action, self.invoke("status", uid[:10]))

    def test_repeatable_install_does_not_overwrite(self):
        one, two = self.temp / "my tools", self.temp / "elsewhere"
        result = self.invoke("install", str(one))
        self.assertEqual(
            shlex.split(result.split("In the task folder, run ")[1]),
            [str(one / "contextpins"), "--list"],
        )
        binary = one / "contextpins"
        self.assertTrue(binary.stat().st_mode & stat.S_IXUSR)
        self.invoke("install", str(two), entry=binary)
        self.assertEqual(binary.read_bytes(), (two / binary.name).read_bytes())
        self.assertIn("Left untouched", self.invoke("install", str(two), exit=2))
        self.invoke("install-skill", entry=binary)
        skill = self.root / ".agents/skills/contextpins/SKILL.md"
        self.assertEqual(
            skill.read_bytes(), (ENTRY.parent / "skills/contextpins/SKILL.md").read_bytes()
        )
        self.assertEqual(
            (skill.parent / "agents/openai.yaml").read_bytes(),
            (ENTRY.parent / "skills/contextpins/agents/openai.yaml").read_bytes(),
        )
        skill.write_text("custom")
        self.invoke("install-skill", exit=2)
        self.assertEqual(skill.read_text(), "custom")
        self.assertFalse(list(self.home.iterdir()))

    def test_installed_application_carries_dependency_notices(self):
        destination = self.temp / "licenses"
        self.invoke("install", str(destination))
        names = [
            "LICENSE",
            "vendor/README.md",
            "vendor/websockets.LICENSE",
            "vendor/async-timeout.LICENSE",
            "vendor/typeshed.LICENSE",
            "vendor/python.LICENSE",
        ]
        with zipfile.ZipFile(destination / "contextpins") as app:
            for name in names:
                self.assertEqual(app.read(name), (ENTRY.parent / name).read_bytes())
            self.assertIn(b"Apache License", app.read("vendor/typeshed.LICENSE"))
            self.assertIn(b"PYTHON SOFTWARE FOUNDATION", app.read("vendor/python.LICENSE"))

    def test_foreign_skill_path(self):
        link = self.root / ".agents"
        link.symlink_to(self.home, target_is_directory=True)
        self.assertIn(str(link), self.invoke("install-skill", exit=2))
        self.assertFalse(list(self.home.iterdir()))

    def test_incomplete_skill_does_not_touch_project(self):
        source = self.temp / "skills/contextpins"
        source.mkdir(parents=True)
        (source / "SKILL.md").write_text("only the manifest")
        launcher = self.temp / "run"
        launcher.touch()
        binary = self.temp / "contextpins"
        with zipfile.ZipFile(binary, "w") as archive:
            archive.writestr("skill/SKILL.md", "only the manifest")
        for entry in (launcher, binary):
            with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, "skill files"):
                cli.install_skill(self.root, entry)
            self.assertFalse((self.root / ".agents").exists())

    def test_skill_write_failure_removes_only_unchanged_files(self):
        target = self.root / ".agents/skills/contextpins"
        metadata = target / "agents/openai.yaml"
        manifest = target / "SKILL.md"
        original = Path.open

        def interrupt(path, mode="r", *args, **kwargs):
            if path == manifest and mode == "xb":
                self.assertTrue(metadata.is_file())
                if edited:
                    metadata.write_text("changed")
                    (target / "other").touch()
                raise OSError("write failed")
            return original(path, mode, *args, **kwargs)

        for edited in (False, True):
            with patch.object(Path, "open", interrupt), self.assertRaisesRegex(OSError, "write failed"):
                cli.install_skill(self.root, ENTRY)
            if edited:
                self.assertEqual(metadata.read_text(), "changed")
                self.assertTrue((target / "other").exists())
            else:
                self.assertFalse((self.root / ".agents").exists())

    def test_duplicate_protection_is_limited_to_bound_notes(self):
        for _ in range(2):
            text = self.invoke("paste", "Keep CSV.")
            self.assertIn("Each paste command creates a new note.", text)
        first, second = json.loads(self.invoke("status", "--json"))
        self.assertNotEqual(first["id"], second["id"])
        self.assertNotIn("duplicate protection", self.invoke("forget", first["id"], "--yes"))
        self.assertEqual(json.loads(self.invoke("status", "--json")), [second])
        with Book(self.state) as book:
            bound, _ = book.create(self.root, self.target, "Keep CSV.", self.pin)
        self.assertIn("duplicate protection", self.invoke("forget", bound["id"], "--yes"))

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
        self.assertEqual(json.loads(self.invoke("status", "--json", root=self.home)), [])
        self.invoke("send", uid, exit=2)
        self.invoke("withdraw", uid, exit=2)
        self.invoke("record", uid, tid, "--watch", src.name)
        self.assertEqual(
            json.loads(self.invoke("status", uid[:8], "--json"))[0]["check"]["state"], "pass"
        )
        src.write_text("data = 2\n")
        self.assertIn("STALE ", self.invoke("status"))
        self.invoke("record", uid, tid, "--watch", src.name, exit=1)
        self.assertIn("FAIL ", self.invoke("status"))
        self.invoke("forget", uid[:8], "--yes")
        self.assertFalse(list((self.root / ".contextpins").glob("*.json")))
        self.assertEqual(json.loads(self.invoke("status", "--json")), [])

    def test_extra_watches_keep_the_pinned_group_and_flag_later_edits(self):
        (self.root / "example.py").write_text(
            "import unittest, codebase\nclass Test(unittest.TestCase):\n"
            "    def test_old(self): self.assertEqual(codebase.data, 1)\n"
        )
        (self.root / "codebase.py").write_text("from amounts import data\n")
        dependency = self.root / "amounts.py"
        dependency.write_text("data = 1\n")
        request = self.invoke(
            "paste", "--test", "example.Test.test_old", "--watch", "codebase.py", "CSV"
        )
        self.assertIn("Append --watch", request)
        args = shlex.split(request.splitlines()[-1])[3:]
        self.invoke(*args, "--watch=amounts.py")
        status = self.invoke("status")
        self.assertIn("PASS ", status)
        self.assertIn("Watched  codebase.py  (pinned)", status)
        self.assertIn("Watched  amounts.py  (unpinned)", status)
        self.assertNotIn("Missing watches", status)
        dependency.write_text("data = 2\n")
        self.assertIn("STALE ", self.invoke("status"))
        self.invoke(*[a for a in args if not a.startswith("--watch")], "--watch=amounts.py", exit=1)
        status = self.invoke("status")
        self.assertIn("INVALID", status)
        self.assertIn("Missing watches  codebase.py", status)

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

    def test_record_rejects_malformed_full_ids_before_writing(self):
        for uid in ("z" * 36, "abcdef12-xxxx-4af1-8078-123456789abc"):
            with self.subTest(uid=uid):
                output = self.invoke("record", uid, "sample.Case.test_old", "--watch", "a.py", exit=2)
                self.assertIn("Expected a canonical UUID.", output)
                self.assertFalse((self.root / ".contextpins").exists())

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

    def test_pinned_input_survives_program_edits_but_not_fixture_changes(self):
        fixture = self.root / "archive 2019.csv"
        fixture.write_text("a;1")
        (self.root / "importer.py").write_text("value = 1")
        test = self.root / "test_import.py"
        test.write_text(
            "import unittest, importer\nfrom pathlib import Path\n"
            "Path('imported').touch()\n"
            "class Legacy(unittest.TestCase):\n"
            "    def test_2019(self): self.assertEqual(Path('archive 2019.csv').read_text(), 'a;1')\n"
        )
        tid = "test_import.Legacy.test_2019"
        self.assertIn(
            "Test not found",
            self.invoke("paste", "--test", tid.replace("2019", "2018"), "Old CSV", exit=2),
        )
        self.assertFalse((self.root / "imported").exists())
        self.assertFalse(self.state.exists())
        request = self.invoke(
            "paste", "--test", tid, "--watch", "importer.py", "--fixture", fixture.name, "Old CSV"
        )
        command = shlex.split(request.splitlines()[-1])
        self.assertEqual(command[:4], ["python3", "-I", str(ENTRY), "record"])
        self.assertIn("--fixture-check=", request)
        fixture.write_text("a;2")
        self.assertIn("STALE", self.invoke(*command[3:], exit=1))
        self.assertFalse((self.root / "imported").exists())
        self.assertIn("STALE", self.invoke("status"))
        fixture.write_text("a;1")
        self.invoke(*command[3:])
        self.assertEqual(json.loads(self.invoke("status", "--json"))[0]["check"]["state"], "pass")
        fixture.write_text("a;2")
        self.assertIn("STALE", self.invoke("status"))
        self.invoke(*[a for a in command[3:] if not a.startswith("--fixture-check")], exit=1)
        self.assertIn("INVALID", self.invoke("status"))

    def test_fixture_with_agent_selected_source(self):
        f = self.root / "old.txt"
        f.write_text("a")
        (self.root / "source.py").write_text("value = 'a'")
        (self.root / "test_it.py").write_text(
            "from pathlib import Path\nimport unittest, source\n"
            "class Check(unittest.TestCase):\n"
            "    def test_it(self): self.assertEqual(source.value,Path('old.txt').read_text())\n"
        )
        instruction = self.invoke("paste", "--fixture", "./old.txt", "Old input still matters")
        command = shlex.split(
            instruction.splitlines()[-1]
            .replace("TEST_ID", "test_it.Check.test_it")
            .replace("SOURCE_FILE", "./source.py")
        )
        self.invoke(*command[3:])
        status = self.invoke("status")
        self.assertIn("PASS   One named test passed.", status)
        self.assertIn("Pinned input  old.txt", status)
        self.assertIn("Watched  source.py  (unpinned)", status)
        self.assertEqual(status.count("old.txt"), 1)
        f.write_text("b")
        self.assertIn("Changed or unavailable  old.txt", self.invoke("status"))
        (self.root / "source.py").write_text("value = 'b'")
        check = json.loads(self.invoke("status", "--json"))[0]["check"]
        self.assertEqual(check["state"], "stale")
        self.assertEqual(check["changed_or_missing"], ["old.txt", "source.py"])
        f.unlink()
        self.assertIn("missing", self.invoke(*command[3:], exit=1))
        self.assertEqual(json.loads(self.invoke("status", "--json"))[0]["check"]["state"], "stale")

    def test_project_local_storage_rejected(self):
        self.env["CONTEXTPINS_HOME"] = str(self.root / ".private")
        self.assertIn("outside", self.invoke("paste", "123", exit=2))
        self.assertFalse((self.root / ".private").exists())
        separate = self.temp / "other"
        (separate / ".git").mkdir(parents=True)
        self.env["CONTEXTPINS_HOME"] = str(separate / "notes")
        self.assertIn("outside", self.invoke("paste", "123", exit=2))
        self.assertFalse((separate / "notes").exists())

    def test_default_storage_is_also_kept_out_of_projects(self):
        del self.env["CONTEXTPINS_HOME"]
        (self.home / ".git").mkdir()
        self.assertIn("outside", self.invoke("paste", "123", exit=2))
        self.assertFalse((self.home / ".local").exists())
        self.env["HOME"] = str(self.root / "some-home")
        self.assertIn("outside", self.invoke("paste", "123", exit=2))
        self.assertFalse((self.root / "some-home").exists())

    def test_home_path_in_command_is_private_and_quoted(self):
        install = self.home / "an example 'with' spaces"
        self.invoke("install", str(install))
        body = self.invoke("paste", "compatibility", entry=install / "contextpins")
        last = body.splitlines()[-1]
        self.assertIn('"$HOME"/', last)
        self.assertNotIn(str(self.home), last)
        self.assertEqual(shlex.split(last)[2], "$HOME/" + install.name + "/contextpins")

    def test_explicit_project_install_is_guarded(self):
        target = self.temp / "another project"
        self.invoke("install-skill", str(target), exit=2)
        self.assertFalse(target.exists())
        self.assertFalse((self.root / ".agents").exists())
        target.mkdir()
        self.invoke("install-skill", str(target))
        self.assertTrue((target / ".agents/skills/contextpins/SKILL.md").is_file())
        self.assertFalse((self.root / ".agents").exists())

    def test_title_and_session_label_cannot_share_the_same_slot(self):
        socket = "/test/" + "a" * 16 + "-" + "1" * 12 + "-reports.sock"
        job = replace(self.target, title="Résumé", socket=socket)
        plain = replace(self.target, title="[reports] Résumé")
        self.assertNotEqual(
            cli.target_label(job).splitlines()[0], cli.target_label(plain).splitlines()[0]
        )
        self.assertIn("[reports] Résumé", cli.target_label(plain))
        self.assertIn("Job [reports]", cli.target_label(job))

    def test_distinguish_one_comma_in_a_path_from_two_file_names(self):
        for name in ("a.py", "b.py", "a.py, b.py"):
            (self.root / name).write_text("# code")
        records = []
        for paths in (["a.py", "b.py"], ["a.py, b.py"]):
            line = self.invoke("paste", *("--watch=" + p for p in paths), "Keep it.")
            args = shlex.split(line.splitlines()[-1])
            uid = args[4]
            self.assertEqual([x[8:] for x in args if x.startswith("--watch=")], paths)
            info = json.loads(self.invoke("status", uid, "--json"))[0]
            self.assertEqual(info["pinned_watches"], paths)
            status = self.invoke("status", uid)
            records.append(next(s for s in status.splitlines() if "Watched" in s))
        self.assertNotEqual(*records)
        self.assertIn('"a.py, b.py"', records[1])

    def test_unicode_test_id_is_visible_and_transmitted_unchanged(self):
        name = "test_total\ufe0f"
        test = "test_check.Price." + name
        (self.root / "watch.py").write_text("# example")
        (self.root / "test_check.py").write_text(
            "import unittest\nclass Price(unittest.TestCase):\n"
            "    def test_total(self): self.fail()\n"
            f"    def {name}(self): self.assertTrue(True)\n"
        )
        line = self.invoke("paste", "--test", test, "--watch", "watch.py", "Keep both.")
        args = shlex.split(line.splitlines()[-1])
        self.assertEqual(args[5], test)
        recorded = self.invoke(*args[3:])
        self.assertIn("PASS", recorded)
        self.assertIn(r"test_total\ufe0f", recorded)
        self.assertIn(r"test_total\ufe0f", self.invoke("status", args[4]))
        info = json.loads(self.invoke("status", args[4], "--json"))[0]
        self.assertEqual(info["check"]["test"], test)

    def test_labels_are_local_display_hints(self):
        socket = "/test/" + "a" * 16 + "-" + "1" * 12 + "-import_2019.sock"
        name = session.label_for(socket)
        self.assertEqual(name, "import_2019")
        self.assertIn("[import_2019]", cli.target_label(replace(self.target, socket=socket)))
        self.assertIsNone(session.label_for("copied.sock"))
        for bad in ("..", "one/two", "\n", "z" * 25):
            with self.assertRaises(ValueError):
                session.start(self.root, label=bad)

    def test_pasted_command_in_matching_copy_must_not_run_tests(self):
        (self.root / "test_module.py").write_text(
            "from pathlib import Path\nimport unittest\n"
            "Path('imported').touch()\nclass Case(unittest.TestCase):\n"
            "    def test_example(self): self.assertTrue(True)\n"
        )
        (self.root / "source.py").write_text("x = True\n")
        cmd = shlex.split(
            self.invoke(
                "paste", "--test", "test_module.Case.test_example", "--watch", "source.py", "One"
            ).splitlines()[-1]
        )
        copied = self.temp / "copied"
        shutil.copytree(self.root, copied)
        self.assertIn("another project", self.invoke(*cmd[3:], root=copied, exit=2))
        self.assertFalse((copied / ".contextpins").exists())
        self.assertFalse((copied / "imported").exists())
        self.invoke(*cmd[3:])
        self.assertTrue((self.root / "imported").exists())

    def test_pinned_input_cannot_pose_as_source_via_hard_link(self):
        fixture = self.root / "legacy.csv"
        fixture.write_text("row")
        alias = self.root / "other"
        os.link(fixture, alias)
        self.assertIn(
            "separately",
            self.invoke("paste", "--fixture", fixture.name, "--watch", alias.name, "One", exit=2),
        )
        (self.root / "test_csv.py").write_text(
            "import unittest\nfrom pathlib import Path\n"
            "Path('imported').touch()\nclass Case(unittest.TestCase):\n"
            "    def test_data(self): self.assertTrue(True)\n"
        )
        msg = self.invoke(
            "paste", "--fixture", fixture.name, "--test", "test_csv.Case.test_data", "One"
        )
        command = shlex.split(msg.splitlines()[-1].replace("SOURCE_FILE", alias.name))
        self.assertIn("separately", self.invoke(*command[3:], exit=2))
        self.assertFalse((self.root / "imported").exists())
        self.assertEqual(json.loads(self.invoke("status", "--json"))[0]["check"]["state"], "invalid")
        self.assertNotIn("PASS ", self.invoke("status"))

    def test_shutdown_allows_server_to_remove_socket(self):
        from unittest.mock import Mock

        process = Mock()
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired("owned", 1.5), 0]
        session._close(process, server=True)
        self.assertEqual(process.terminate.call_count, 2)
        process.kill.assert_not_called()
        done = Mock()
        done.poll.return_value = 0
        session._close(done, server=True)
        done.terminate.assert_not_called()
