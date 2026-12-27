import json
import os
import py_compile
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from contextpins import evidence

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
        self.store = self.root / ".contextpins"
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
        archive = self.root / "context pins.pyz"
        with ZipFile(archive, "w") as app:
            app.write(evidence.__file__, "contextpins/evidence.py")
            app.writestr("contextpins/__init__.py", "")
            app.writestr(
                "__main__.py",
                "import sys, pathlib\n"
                "from contextpins.evidence import record\n"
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

    def test_expectations_are_checked_before_import_and_replace_old_pass(self):
        def guarded():
            return evidence.record(
                self.root,
                self.note,
                TEST,
                WATCH,
                expected_thread=self.thread,
                expected_sha256=self.pin["test_sha256"],
            )

        self.assertEqual(guarded()["state"], "pass")
        self.example(PASS, before="Path('imported').touch()")
        for value in (str(uuid4()), "invalid", None):
            with self.subTest(thread=value), patch.dict(os.environ):
                if value is None:
                    del os.environ["CODEX_THREAD_ID"]
                else:
                    os.environ["CODEX_THREAD_ID"] = value
                result = guarded()
                self.assertEqual(result["state"], "invalid")
                self.assertEqual(result, self.status())
                self.assertFalse((self.root / "imported").exists())
        result = guarded()
        self.assertEqual(result["state"], "stale")
        self.assertEqual(result, self.status())
        self.assertFalse((self.root / "imported").exists())
        self.example(PASS)
        self.assertEqual(result, self.status())
        self.assertEqual(guarded()["state"], "pass")

    def test_invalid_expectations(self):
        for options in ({"expected_thread": "invalid"}, {"expected_sha256": "abc"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                evidence.record(self.root, self.note, TEST, WATCH, **options)
        self.assertFalse(self.store.exists())

    def test_worker_rechecks_test_before_import(self):
        run = evidence._run

        def change_test(*args):
            self.example(PASS, before="Path('imported').touch()")
            return run(*args)

        with patch.object(evidence, "_run", change_test):
            result = evidence.record(
                self.root, self.note, TEST, WATCH, expected_sha256=self.pin["test_sha256"]
            )
        self.assertFalse((self.root / "imported").exists())
        self.assertEqual(result["state"], "stale")
        self.assertEqual(result, self.status())

    def test_test_and_watch_choices_must_match(self):
        self.run_test()
        self.assertEqual(self.status(evidence.make_pin(self.root, None, []))["state"], "pass")
        other = TEST.replace("test_rule", "test_unrelated")
        self.assertEqual(self.status(evidence.make_pin(self.root, other, WATCH))["state"], "invalid")
        (self.root / "other.py").touch()
        self.assertEqual(
            self.status(evidence.make_pin(self.root, None, ["other.py"]))["state"], "invalid"
        )

    def test_added_watch_tracks_imported_dependency_through_recheck(self):
        dependency = self.root / "dependency.py"
        dependency.write_text("value = 1\n")
        self.subject.write_text("from dependency import value\n")
        watches = WATCH + [dependency.name]
        result = evidence.record(self.root, self.note, TEST, watches)
        self.assertEqual(result["state"], "pass")
        self.assertEqual(self.status(), result)
        legacy = self.pin.copy()
        del legacy["fixtures"]
        self.assertEqual(self.status(legacy), result)

        dependency.write_text("value = 2\n")
        stale = self.status()
        self.assertEqual(stale["state"], "stale")
        self.assertEqual(stale["changed_or_missing"], [dependency.name])
        storage = self.root / "private"
        evidence.initialize_receipts(storage)
        plan = evidence.recheck_plan(self.root, self.note, self.pin, self.thread, 0, storage)
        self.assertEqual(plan.pin["watches"], sorted(watches))
        local = evidence.record(
            self.root,
            self.note,
            TEST,
            plan.pin["watches"],
            expected_sha256=plan.pin["test_sha256"],
            recheck=plan,
        )
        self.assertEqual(local["state"], "fail")
        self.assertEqual(
            evidence.inspect_receipt(self.root, self.note, self.pin, None, 0, storage=storage), local
        )
        self.assertEqual(self.status(), stale)

    def test_extra_watch_cannot_replace_or_reclassify_pinned_files(self):
        (self.root / "extra.py").touch()
        (self.root / "fixed.txt").write_text("1")
        self.example("Path('subject.py').read_bytes(); Path('fixed.txt').read_bytes()")
        self.pin = evidence.make_pin(self.root, TEST, WATCH, ["fixed.txt"])
        for sources, inputs, state in (
            (WATCH, ["fixed.txt"], "pass"),
            ([], ["fixed.txt"], "invalid"),
            (WATCH, [], "invalid"),
            ([], ["fixed.txt", *WATCH], "invalid"),
            (WATCH + ["fixed.txt"], [], "open"),
        ):
            with self.subTest(sources=sources, inputs=inputs):
                watches = sources + ["extra.py"]
                recorded = evidence.make_pin(self.root, TEST, watches, inputs)
                result = evidence.record(
                    self.root, self.note, TEST, watches, expected_fixtures=recorded["fixtures"]
                )
                self.assertEqual(result["state"], "pass")
                self.assertEqual(self.status()["state"], state)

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
            ("return False", "", "invalid"),
            ("return subject.value == 999", "", "invalid"),
            ("return self.verify()\n    async def verify(self): self.fail()", "", "invalid"),
            ("self.assertTrue(self.verify())\n    async def verify(self): self.fail()", "", "invalid"),
            (
                "self.pending = self.verify()\n    async def verify(self): self.fail()",
                "",
                "invalid",
            ),
        ]
        for body, decorator, expected in cases:
            with self.subTest(body=body, decorator=decorator):
                self.example(body, decorator, "print('PRIVATE')\nos.write(2, b'PRIVATE')")
                result = self.run_test()
                self.assertEqual(result["state"], expected)
                self.assertEqual(result, self.status(unpinned))
                self.assertNotIn("PRIVATE", self.path.read_text() + str(result))

    def test_duplicate_class_and_method_are_ambiguous(self):
        for body in (
            "    def test_rule(self): pass\n",
            "class Case(unittest.TestCase):\n    def test_rule(self): pass\n",
            "    def test_sample(self): pass\n    test_rule = test_sample\n",
        ):
            self.example("self.fail()")
            with self.source.open("a") as out:
                out.write(body)
            with self.assertRaisesRegex(ValueError, "Ambiguous test"):
                evidence.check_definition(self.root, TEST)
            self.assertEqual(self.run_test()["state"], "invalid")

    def test_runtime_alias_cannot_pass_as_the_reviewed_test(self):
        self.example("self.fail()")
        with self.source.open("a") as out:
            out.write("    def test_sample(self): pass\nCase.test_rule = Case.test_sample\n")
        evidence.check_definition(self.root, TEST)
        result = self.run_test()
        self.assertEqual(result["state"], "invalid")
        self.assertIn("binding", result["detail"])

    def test_custom_wrappers_cannot_stand_in_for_the_reviewed_test(self):
        for action in (
            "pass",
            "fn(self)",
            "fn(self).close()",
            "try: fn(self)\n        except AssertionError: pass",
        ):
            with self.subTest(action=action):
                self.example(
                    "self.fail()",
                    "@wrap",
                    "import functools\n"
                    "def wrap(fn):\n"
                    "    @functools.wraps(fn)\n"
                    f"    def wrapped(self):\n        {action}\n"
                    "    return wrapped",
                )
                if ".close()" in action:
                    self.source.write_text(
                        self.source.read_text().replace("def test_rule", "async def test_rule")
                    )
                evidence.check_definition(self.root, TEST)
                self.assertEqual(self.run_test()["state"], "invalid")

    def test_standard_patch_and_stacked_patches(self):
        self.example(
            "self.assertEqual(subject.value, 3)",
            "@patch('subject.value', 3)\n    @patch('subject.value', 2)",
            "from unittest.mock import patch",
        )
        self.assertEqual(self.run_test()["state"], "pass")

    def test_patch_dict_and_bound_method_must_agree(self):
        self.example(
            "self.assertEqual(os.environ['SELECTED'], 'yes')",
            "@patch.dict(os.environ, {'SELECTED': 'yes'})\n    @patch('subject.value', 3)",
            "from unittest.mock import patch",
        )
        self.assertEqual(self.run_test()["state"], "pass")
        self.example("self.fail()", before="import functools\nfrom unittest.mock import patch")
        with self.source.open("a") as out:
            out.write(
                "    @patch('subject.value', 3)\n"
                "    def test_sample(self): pass\n"
                "Case.test_rule = functools.wraps(Case.test_rule)(Case.test_sample)\n"
            )
        self.assertEqual(self.run_test()["state"], "invalid")

    def test_uncaught_background_failure_cannot_pass(self):
        self.example(
            "job = Thread(target=self.fail); job.start(); job.join()",
            before="from threading import Thread",
        )
        self.assertEqual(self.run_test()["state"], "error")
        self.source.write_text(
            "import asyncio, unittest\n"
            "class Case(unittest.IsolatedAsyncioTestCase):\n"
            "    async def verify(self): self.fail()\n"
            "    async def test_rule(self):\n"
            "        asyncio.create_task(self.verify())\n"
            "        await asyncio.sleep(0)\n"
        )
        self.assertEqual(self.run_test()["state"], "error")

    def test_empty_or_wrong_test(self):
        for body in (
            "def run(self, result): pass",
            "def run(self, result):\n"
            "        result.startTest(self)\n"
            "        result.addSuccess(self)\n"
            "        result.stopTest(self)",
            "def id(self): return 'wrong'",
            "test_rule = None",
            "test_rule = unittest.TestCase.tearDown",
        ):
            with self.subTest(body=body):
                self.example(PASS)
                with self.source.open("a") as out:
                    out.write("    " + body + "\n")
                self.assertEqual(self.run_test()["state"], "invalid")

    def test_async_and_decorated_methods(self):
        for body, decorator, expected in (
            (PASS, "", "pass"),
            ("self.fail()", "", "fail"),
            ("return False", "", "invalid"),
            ("self.fail()", "@unittest.skip('later')", "skipped"),
            ("self.fail()", "@unittest.expectedFailure", "skipped"),
            ("self.assertEqual(subject.value, 3)", "@patch('subject.value', 3)", "pass"),
        ):
            with self.subTest(body=body, decorator=decorator):
                self.source.write_text(
                    "import unittest, subject\nfrom unittest.mock import patch\n"
                    "class Case(unittest.IsolatedAsyncioTestCase):\n"
                    f"    {decorator}\n    async def test_rule(self): {body}\n"
                )
                self.assertEqual(self.run_test()["state"], expected)

    def test_watched_module_shadowed_by_runner(self):
        self.example("self.assertEqual(json.dumps(1), '1')", before="import json")
        for name in ("json.py", "json/__init__.py", "src/json.py"):
            with self.subTest(name=name):
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("value = 1\n")
                pin = evidence.make_pin(self.root, TEST, [name])
                result = evidence.record(self.root, self.note, TEST, [name])
                self.assertEqual(result["state"], "invalid")
                self.assertIn("module", result["detail"])
                self.assertEqual(result, self.status(pin))
                path.unlink()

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

    def test_simultaneous_first_records(self):
        ids = [str(uuid4()) for _ in range(6)]
        ready = threading.Barrier(len(ids))

        def first(uid):
            ready.wait(timeout=5)
            return evidence.record(self.root, uid, TEST, WATCH)

        with ThreadPoolExecutor(len(ids)) as pool:
            results = list(pool.map(first, ids))
        for uid, result in zip(ids, results):
            self.assertEqual(result["state"], "pass")
            self.assertEqual(evidence.inspect_receipt(self.root, uid, self.pin, self.thread, 0), result)

    def test_snapshot_rechecked_after_hashing(self):
        self.example("self.assertFalse(Path('fail').exists())")
        self.pin = evidence.make_pin(self.root, TEST, WATCH)
        self.assertEqual(self.run_test()["state"], "pass")
        original = evidence._drift

        def rerun(*args):
            if not (self.root / "fail").exists():
                (self.root / "fail").touch()
                self.assertEqual(self.run_test()["state"], "fail")
            return original(*args)

        with patch.object(evidence, "_drift", rerun):
            self.assertEqual(self.status()["state"], "fail")

    def test_repeated_receipt_churn_is_bounded(self):
        self.run_test()

        def always_changing(*args):
            with (
                patch.object(evidence, "_drift", return_value=None),
                patch.object(evidence, "_run", return_value="pass"),
            ):
                self.run_test()

        with patch.object(evidence, "_drift", side_effect=always_changing) as drift:
            self.assertEqual(self.status()["state"], "stale")
            self.assertEqual(drift.call_count, 2)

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

    def test_receipt_requires_python_open_attempts_for_all_pinned_inputs(self):
        fixed = ["legacy data.csv", "year.csv"]
        for name in fixed:
            (self.root / name).write_bytes(b"old")
        read = "self.assertEqual(Path('legacy data.csv').read_bytes(), b'old')"
        second = "self.assertEqual(Path('year.csv').read_text(), 'old')"
        for body, before, state in (
            (PASS, "", "open"),
            (read, "", "open"),
            (second, "Path('legacy data.csv').read_bytes()", "open"),
            (read + "; Path('year.csv').open('a').close()", "", "open"),
            (read + "; " + second, "", "pass"),
            ("self.fail()", "", "fail"),
            ("self.skipTest('later')", "", "skipped"),
            # A request to open a file cannot establish that its contents were tested.
            ("Path('legacy data.csv').open().close(); Path('year.csv').open().close()", "", "pass"),
        ):
            with self.subTest(body=body):
                self.example(body, before=before)
                self.pin = evidence.make_pin(self.root, TEST, WATCH, fixed)
                result = evidence.record(
                    self.root, self.note, TEST, WATCH, expected_fixtures=self.pin["fixtures"]
                )
                self.assertEqual(result["state"], state)
                self.assertEqual(result, self.status())
        self.assertEqual(evidence.record(self.root, self.note, TEST, WATCH + fixed)["state"], "pass")
        self.assertEqual(self.status()["state"], "open")
        (self.root / fixed[0]).write_text("different")
        self.assertEqual(self.status()["state"], "stale")

    def test_open_observation_checks_actual_path_and_distinguishes_data_from_code(self):
        fixed = ["json.py"]
        (self.root / "json.py").write_text("original")
        (self.root / "samples/tools").mkdir(parents=True)
        (self.root / "samples/json.py").write_text("other")
        (self.root / "tools").symlink_to("samples/tools", target_is_directory=True)
        for path, state in (
            ("json.py", "pass"),
            ("samples/../json.py", "pass"),
            ("tools/../json.py", "open"),
        ):
            with self.subTest(path=path):
                self.example(f"self.assertTrue(Path({path!r}).read_text())")
                self.pin = evidence.make_pin(self.root, TEST, WATCH, fixed)
                check = evidence.record(
                    self.root, self.note, TEST, WATCH, expected_fixtures=self.pin["fixtures"]
                )
                self.assertEqual(check["state"], state)
                self.assertEqual(check, self.status())
        data = json.loads(self.path.read_text())
        del data["fixture_checks"]
        self.path.write_text(json.dumps(data))
        self.assertEqual(self.status()["state"], "invalid")
        with self.assertRaises(ValueError):
            evidence.remove_receipt(self.root, self.note)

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

    def test_matching_id_is_insufficient_to_replace_or_remove_a_damaged_receipt(self):
        self.run_test()
        original = self.path.read_text()
        data = json.loads(original)
        for raw in (
            json.dumps(dict(contextpins_v1=self.note, user="keep")),
            json.dumps(dict(data, user="keep")),
            json.dumps(dict(data, hashes={"subject.py": "bad"})),
            json.dumps(dict(data, at=1e300)),
            '{"result": "fail", ' + original[1:],
            "[" * 5000 + "]" * 5000,
        ):
            self.path.write_text(raw)
            self.assertEqual(self.status()["state"], "invalid")
            with self.assertRaises(ValueError):
                self.run_test()
            with self.assertRaises(ValueError):
                evidence.remove_receipt(self.root, self.note)
            self.assertEqual(self.path.read_text(), raw)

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
        self.path.write_text(json.dumps({"contextpins_v1": str(uuid4())}))
        for _ in range(2):
            self.assertEqual(self.status()["state"], "invalid")
            with self.assertRaises(ValueError):
                self.run_test()
            with self.assertRaises(ValueError):
                evidence.remove_receipt(self.root, self.note)
            self.path.unlink()
            self.path.symlink_to(self.subject)
        self.assertEqual(self.subject.read_text(), "value = 1\n")
