import json
import os
import py_compile
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from alsokeep import evidence

TEST = "checks.example.Case.test_rule"
WATCH = ["subject.py"]
PASS = "self.assertEqual(subject.value, 1)"


class Evidence(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.note = str(uuid4())
        self.thread = str(uuid4())
        environment = patch.dict(os.environ, {"CODEX_THREAD_ID": self.thread})
        environment.start()
        self.addCleanup(environment.stop)
        self.store = self.root / ".alsokeep"
        self.path = self.store / (self.note + ".json")
        self.subject = self.root / "subject.py"
        self.subject.write_text("value = 1\n")
        self.source = self.root / "checks" / "example.py"
        self.source.parent.mkdir()
        (self.source.parent / "__init__.py").touch()
        self.example(PASS)
        self.pin = evidence.make_pin(self.root, TEST, WATCH)

    def example(self, body, decorator="", before=""):
        self.source.write_text(
            "import unittest, subject, os\n"
            "from pathlib import Path\n"
            f"{before}\n"
            "class Case(unittest.TestCase):\n"
            "    def test_unrelated(self): self.fail()\n"
            f"    {decorator}\n"
            f"    def test_rule(self): {body}\n"
        )

    def run_test(self):
        return evidence.record(self.root, self.note, TEST, WATCH)

    def status(self, pin=None):
        return evidence.inspect_receipt(self.root, self.note, pin or self.pin, self.thread, 0)

    def test_pin_and_status_have_no_side_effects(self):
        self.example(PASS, before="Path('imported').touch()")
        self.pin = evidence.make_pin(self.root, TEST, WATCH)
        self.assertEqual(self.status()["state"], "open")
        self.assertFalse(self.store.exists())
        marker = self.root / "imported"
        self.assertFalse(marker.exists())
        result = self.run_test()
        self.assertEqual(result["state"], "pass")
        marker.unlink()
        self.assertEqual(self.status(), result)
        self.assertFalse(marker.exists())
        self.assertFalse(list(self.root.rglob("*.pyc")))

    def test_record_from_zipapp(self):
        archive = self.root / "also keep.pyz"
        with ZipFile(archive, "w") as app:
            app.write(evidence.__file__, "alsokeep/evidence.py")
            app.writestr("alsokeep/__init__.py", "")
            app.writestr(
                "__main__.py",
                "import sys, pathlib\n"
                "from alsokeep.evidence import record\n"
                "record(pathlib.Path.cwd(), sys.argv[1], sys.argv[2], ['subject.py'])\n",
            )
        subprocess.run(
            [sys.executable, "-I", "-B", str(archive), self.note, TEST], cwd=self.root, check=True
        )
        self.assertEqual(self.status()["state"], "pass")

    def test_wrong_thread_and_early_receipt(self):
        result = self.run_test()
        check = evidence.inspect_receipt
        self.assertEqual(check(self.root, self.note, self.pin, str(uuid4()), 0)["state"], "invalid")
        self.assertEqual(
            check(self.root, self.note, self.pin, self.thread, result["at"] + 1)["state"], "stale"
        )
        del os.environ["CODEX_THREAD_ID"]
        self.run_test()
        self.assertEqual(self.status()["state"], "invalid")
        self.assertEqual(check(self.root, self.note, self.pin, None, 0)["state"], "pass")

    def test_test_and_watch_choices_must_match(self):
        self.run_test()
        self.assertEqual(self.status(evidence.make_pin(self.root, None, []))["state"], "pass")
        other = TEST.replace("test_rule", "test_unrelated")
        self.assertEqual(self.status(evidence.make_pin(self.root, other, WATCH))["state"], "invalid")
        (self.root / "other.py").touch()
        self.assertEqual(
            self.status(evidence.make_pin(self.root, None, ["other.py"]))["state"], "invalid"
        )

    def test_non_success_outcomes(self):
        unpinned = evidence.make_pin(self.root, None, [])
        cases = [
            ("self.fail('PRIVATE')", "", "fail"),
            ("1/0", "", "error"),
            ("os._exit(0)", "", "error"),
            ("self.skipTest('PRIVATE')", "", "skipped"),
            ("pass", "@unittest.skip('PRIVATE')", "skipped"),
            ("self.fail()", "@unittest.expectedFailure", "skipped"),
            ("pass", "@unittest.expectedFailure", "fail"),
            ("yield self.fail()", "", "invalid"),
        ]
        for body, decorator, expected in cases:
            with self.subTest(body=body, decorator=decorator):
                self.example(body, decorator, "print('PRIVATE')\nos.write(2, b'PRIVATE')")
                result = self.run_test()
                self.assertEqual(result["state"], expected)
                self.assertEqual(result, self.status(unpinned))
                self.assertNotIn("PRIVATE", self.path.read_text() + str(result))

    def test_empty_or_wrong_test(self):
        for body in (
            "def run(self, result): pass",
            "def id(self): return 'wrong'",
            "test_rule = None",
            "test_rule = unittest.TestCase.tearDown",
        ):
            with self.subTest(body=body):
                self.example(PASS)
                with self.source.open("a") as out:
                    out.write("    " + body + "\n")
                self.assertEqual(self.run_test()["state"], "invalid")

    def test_changed_files_before_during_and_after(self):
        self.subject.write_text("value = 1  # ready\n")
        self.run_test()
        self.assertEqual(self.status()["state"], "pass")
        self.subject.write_text("value = 2\n")
        self.assertEqual(self.status()["state"], "stale")
        self.subject.write_text("value = 1  # ready\n")
        self.example("pass")
        self.assertEqual(self.status()["state"], "stale")
        self.assertEqual(self.run_test()["state"], "pass")
        self.assertEqual(self.status()["state"], "stale")
        self.example("Path('subject.py').write_text('value = 2')")
        self.assertEqual(self.run_test()["state"], "stale")
        self.subject.unlink()
        self.assertEqual(self.status(evidence.make_pin(self.root, None, []))["state"], "stale")

    def test_bytecode_from_an_older_same_size_file_is_ignored(self):
        modified = self.subject.stat().st_mtime
        py_compile.compile(
            str(self.subject), invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP
        )
        self.subject.write_text("value = 2\n")
        os.utime(self.subject, (modified, modified))
        self.assertEqual(self.run_test()["state"], "fail")

    def test_interruption_does_not_restore_an_old_pass(self):
        self.run_test()

        def interrupted(*args):
            self.assertEqual(self.status()["state"], "error")
            raise KeyboardInterrupt

        with patch.object(evidence, "_run", interrupted), self.assertRaises(KeyboardInterrupt):
            self.run_test()
        self.assertEqual(self.status()["state"], "error")
        self.assertEqual(self.run_test()["state"], "pass")
        with patch.object(evidence, "_TIMEOUT", 0):
            self.assertEqual(self.run_test()["state"], "error")
        self.assertEqual(self.status()["state"], "error")

    def test_purge_during_run_prevents_republication(self):
        def deleted(*args):
            evidence.remove_receipt(self.root, self.note)
            return "pass"

        with patch.object(evidence, "_run", deleted), self.assertRaises(ValueError):
            self.run_test()
        self.assertEqual(self.status()["state"], "open")

    def test_unreadable_receipts_are_invalid(self):
        self.run_test()
        data = json.loads(self.path.read_text())
        for raw in (
            b"{",
            b"\xff",
            b"X" * 70000,
            json.dumps(dict(data, watches=["../outside"])).encode(),
            json.dumps(dict(data, result="open")).encode(),
            json.dumps(dict(data, hashes={})).encode(),
        ):
            self.path.write_bytes(raw)
            self.assertEqual(self.status()["state"], "invalid")

    def test_bad_paths_and_method_names(self):
        (self.root / "link").symlink_to(self.subject)
        (self.root / "alias").symlink_to(self.source.parent)
        for name in (
            "../subject.py",
            str(self.subject),
            "./subject.py",
            "*",
            "checks",
            "link",
            "alias/example.py",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                evidence.make_pin(self.root, TEST, [name])
        for test in ("*", "checks.example.Case", "checks.example.Case.run", TEST + ";echo ok"):
            with self.subTest(test=test), self.assertRaises(ValueError):
                evidence.make_pin(self.root, test, WATCH)
        with self.assertRaises(ValueError):
            evidence.record(self.root, self.note, TEST, [])
        with self.assertRaises(ValueError):
            evidence.make_pin(self.root, TEST, ["checks/example.py"])
        with self.assertRaises(ValueError):
            evidence.record(self.root, "../wrong", TEST, WATCH)
        self.assertFalse(self.store.exists())

    def test_private_receipt_and_safe_removal(self):
        self.run_test()
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertIn("*", (self.store / ".gitignore").read_text().splitlines())
        other = self.store / "other"
        other.write_text("keep")
        evidence.remove_receipt(self.root, self.note)
        evidence.remove_receipt(self.root, self.note)
        self.assertEqual(self.status()["state"], "open")
        self.assertEqual(other.read_text(), "keep")

    def test_foreign_content_and_symlinks_are_untouched(self):
        self.store.mkdir(mode=0o700)
        marker = self.store / ".gitignore"
        marker.write_text("mine")
        marker.chmod(0o600)
        with self.assertRaises(ValueError):
            self.run_test()
        self.assertEqual(marker.read_text(), "mine")
        marker.unlink()
        self.store.rmdir()
        self.run_test()
        self.path.write_text(json.dumps({"alsokeep_v1": str(uuid4())}))
        for _ in range(2):
            self.assertEqual(self.status()["state"], "invalid")
            with self.assertRaises(ValueError):
                self.run_test()
            with self.assertRaises(ValueError):
                evidence.remove_receipt(self.root, self.note)
            self.path.unlink()
            self.path.symlink_to(self.subject)
        self.assertEqual(self.subject.read_text(), "value = 1\n")
