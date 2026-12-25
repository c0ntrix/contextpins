"""Private local rechecks must not replace the record from the task."""

import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from contextpins import cli, evidence
from contextpins.notes import Book, deliver, report
from contextpins.transport import Target, _identity
from tests.test_notes import Fake


class Terminal(StringIO):
    def isatty(self):
        return True


class Recheck(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        base = Path(area.name).resolve()
        self.root = base / "work"
        self.root.mkdir()
        self.book = Book(base / "private")
        self.addCleanup(self.book.db.close)
        self.test = "test_import.Invoices.test_old"
        self.source = self.root / "money.py"
        self.input = self.root / "old file.csv"
        self.module = self.root / "test_import.py"
        self.calls = self.root / "calls"
        self.source.write_text("value = 725")
        self.input.write_text("725")
        self.module.write_text(
            "import unittest, money\nfrom pathlib import Path\n"
            "class Invoices(unittest.TestCase):\n"
            "    def test_old(self):\n"
            "        with open('calls', 'a') as f: f.write('x')\n"
            "        self.assertEqual(int(Path('old file.csv').read_text()), money.value)\n"
        )

    def setup_note(self, *, bound=False, fixed=True):
        target = None
        if bound:
            target = Target(
                str(self.root),
                _identity(self.root),
                "socket",
                "server",
                str(uuid4()),
                str(uuid4()),
                123,
            )
        pin = evidence.make_pin(
            self.root,
            self.test if fixed else None,
            [self.source.name] if fixed else [],
            [self.input.name],
        )
        self.row, _ = self.book.create(self.root, target, "Old data", pin)
        if bound:
            self.channel = Fake(target)
            self.row = deliver(self.book, self.row, self.root / "run", self.channel)
        env = {"CODEX_THREAD_ID": target.thread} if bound else {}
        with patch.dict(os.environ, env, clear=True):
            result = evidence.record(
                self.root,
                self.row["id"],
                self.test,
                [self.source.name],
                expected_fixtures=pin["fixtures"],
                expected_sha256=pin["test_sha256"],
                expected_thread=target.thread if bound else None,
            )
        self.assertEqual(result["state"], "pass")
        name = self.row["id"] + ".json"
        self.original = self.root / ".contextpins" / name
        self.local = self.book.rechecks / name
        self.first = self.original.read_bytes()

    def replay(self, answer="y", *, effect=None, tty=True):
        stage = Terminal() if tty else StringIO()

        def respond(_):
            preview = stage.getvalue()
            for word in (str(self.root), "Old data", self.test, self.source.name, self.input.name):
                self.assertIn(word, preview)
            self.assertEqual(self.first, self.original.read_bytes())
            if effect:
                effect()
            return answer

        with (
            redirect_stdout(stage),
            patch("sys.stdin", Terminal()),
            patch("builtins.input", respond),
            patch("contextpins.notes.Client", side_effect=AssertionError("unexpected client")),
        ):
            return cli._recheck(self.book, self.root, self.row)

    def test_manual_changes_recheck_separate_and_forget(self):
        self.setup_note(fixed=False)
        self.source.write_text("value = 726")
        self.assertEqual(self.replay(), 1)
        item = report(self.row, self.book.rechecks)
        self.assertEqual((item["delivery"], item["check"]["state"]), ("manual", "stale"))
        self.assertEqual(item["local_check"]["state"], "fail")
        self.source.write_text("value = 725 # revision")
        self.assertEqual(report(self.row, self.book.rechecks)["local_check"]["state"], "stale")
        self.assertEqual(self.replay("yes"), 0)
        self.assertEqual(report(self.row, self.book.rechecks)["local_check"]["state"], "pass")
        self.assertEqual(self.original.read_bytes(), self.first)
        self.assertEqual(self.calls.read_text(), "xxx")
        self.assertEqual(self.local.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.book.discard(self.row, purge=True))
        self.assertFalse(self.original.exists())
        self.assertFalse(self.local.exists())

    def test_view_method_is_optional_sanitized_and_read_only(self):
        self.module.write_text(
            self.module.read_text().replace(
                "def test_old", "@unittest.skipIf(False, 'why')\n    def test_old"
            )
            + "        # \x1b[2J hidden\n"
            + "    def test_other(self): pass\n"
        )
        self.setup_note()
        for answer, viewing in [("\n", False), ("v\n\n", True)]:
            stage = Terminal()
            with redirect_stdout(stage), patch("sys.stdin", Terminal(answer)):
                self.assertEqual(cli._recheck(self.book, self.root, self.row), 0)
            shown = stage.getvalue()
            self.assertIn("test_import.py:4", shown)
            self.assertEqual("@unittest.skipIf" in shown, viewing)
            self.assertEqual("self.assertEqual" in shown, viewing)
            self.assertNotIn("test_other", shown)
            self.assertNotIn("\x1b", shown)
            self.assertIn("No test ran", shown)
        self.assertEqual(self.calls.read_text(), "x")
        self.assertFalse(self.local.exists())

    def test_review_uses_recorded_method_and_caps_length(self):
        self.module.write_text(self.module.read_text() + "        pass\n" * 50)
        self.setup_note()
        stage = Terminal()
        with redirect_stdout(stage), patch("sys.stdin", Terminal("v\ny\n")):
            self.assertEqual(cli._recheck(self.book, self.root, self.row), 0)
        self.assertIn("More lines in the file", stage.getvalue())
        self.assertLess(stage.getvalue().count("  pass\n"), 32)
        self.assertEqual(self.calls.read_text(), "xx")
        self.assertEqual(self.original.read_bytes(), self.first)
        self.assertTrue(self.local.exists())

    def test_review_refuses_to_show_changed_test(self):
        self.setup_note()

        def change():
            self.module.write_text(self.module.read_text() + "# edit\n")

        with self.assertRaisesRegex(ValueError, "changed"):
            self.replay("v", effect=change)
        self.assertEqual(self.calls.read_text(), "x")
        self.assertFalse(self.local.exists())

    def test_bound_recheck_is_local_and_no_resend(self):
        self.setup_note(bound=True)
        self.source.write_text("value = 725 # fixed")
        with patch.dict(os.environ, {"CODEX_THREAD_ID": str(uuid4())}):
            self.assertEqual(self.replay(), 0)
        self.assertIsNone(json.loads(self.local.read_bytes())["thread"])
        self.assertEqual(self.original.read_bytes(), self.first)
        item = report(self.row, self.book.rechecks)
        self.assertEqual((item["delivery"], item["check"]["state"]), ("accepted", "stale"))
        self.assertEqual(item["local_check"]["state"], "pass")
        self.assertEqual(len(self.channel.writes), 1)

    def test_rejects_replaced_original_thread(self):
        self.setup_note(bound=True)
        data = dict(json.loads(self.first), thread=str(uuid4()))
        self.original.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "match"):
            self.replay()
        self.assertEqual(self.calls.read_text(), "x")
        self.assertFalse(self.local.exists())

    def test_non_interactive_cancel_and_edit_during_confirmation(self):
        self.setup_note()
        with self.assertRaisesRegex(ValueError, "interactive"):
            self.replay(tty=False)
        for reply in ("", "no", "run now"):
            self.assertEqual(self.replay(reply), 0)
        with self.assertRaisesRegex(ValueError, "changed"):
            self.replay(effect=lambda: self.source.write_text("value = 726"))
        self.assertEqual(self.calls.read_text(), "x")
        self.assertFalse(self.local.exists())
        self.assertIsNone(report(self.row, self.book.rechecks)["local_check"])

    def test_no_changed_input_or_test_even_when_test_was_unpinned(self):
        self.setup_note(fixed=False)
        self.input.write_text("726")
        with self.assertRaisesRegex(ValueError, "input changed"):
            self.replay()
        self.input.write_text("725")
        self.module.write_text(self.module.read_text() + "\n# edit")
        with self.assertRaisesRegex(ValueError, "Test file changed"):
            self.replay()
        self.assertFalse(self.local.exists())
        self.assertEqual(self.calls.read_text(), "x")

    def test_damaged_recording_explains_where_to_look_without_running(self):
        self.setup_note()
        data = json.loads(self.first)
        for raw in (
            self.first[:-1],
            b"\xff",
            json.dumps(dict(data, thread="malformed")).encode(),
            json.dumps(dict(data, contextpins_v1=str(uuid4()))).encode(),
        ):
            with self.subTest(raw=raw[:12]):
                self.original.write_bytes(raw)
                self.assertEqual(report(self.row, self.book.rechecks)["check"]["state"], "invalid")
                with self.assertRaisesRegex(ValueError, r"Invalid receipt.*\.contextpins") as err:
                    self.replay()
                self.assertIn(self.original.name, str(err.exception))
                self.assertEqual(self.original.read_bytes(), raw)
                self.assertFalse(self.local.exists())
                self.assertEqual(self.calls.read_text(), "x")
        self.assertTrue(self.book.discard(self.row, purge=True))
        self.assertEqual(self.original.read_bytes(), raw)

    def test_invalid_private_result_is_preserved(self):
        self.setup_note()
        self.assertEqual(self.replay(), 0)
        self.local.write_text("broken")
        self.assertEqual(report(self.row, self.book.rechecks)["local_check"]["state"], "invalid")
        with self.assertRaisesRegex(ValueError, "Invalid receipt.*rechecks"):
            self.replay()
        self.assertTrue(self.book.discard(self.row, purge=True))
        self.assertFalse(self.original.exists())
        self.assertEqual(self.local.read_text(), "broken")
        self.assertEqual(self.calls.read_text(), "xx")

    def test_records_are_not_interchangeable(self):
        self.setup_note(fixed=False)
        self.assertEqual(self.replay(), 0)
        latest = self.local.read_bytes()
        self.local.write_bytes(self.first)
        self.original.write_bytes(latest)
        result = report(self.row, self.book.rechecks)
        self.assertEqual(result["check"]["state"], "invalid")
        self.assertEqual(result["local_check"]["state"], "invalid")
        self.assertTrue(self.book.discard(self.row, purge=True))
        self.assertEqual(self.original.read_bytes(), latest)
        self.assertEqual(self.local.read_bytes(), self.first)

    def test_local_pass_does_not_clear_a_replacement_recording(self):
        with self.module.open("a") as out:
            out.write("    def test_real(self): self.fail()\n")
        self.setup_note(fixed=False)
        self.assertEqual(self.replay(), 0)
        saved = self.local.read_bytes()
        evidence.record(
            self.root,
            self.row["id"],
            "test_import.Invoices.test_real",
            [self.source.name],
            expected_fixtures=self.row["pin"]["fixtures"],
        )
        item = report(self.row, self.book.rechecks)
        self.assertEqual(item["check"]["state"], "fail")
        self.assertEqual(item["local_check"]["state"], "stale")
        self.assertEqual(item["local_check"]["previous_state"], "pass")
        self.assertIn("earlier", item["local_check"]["detail"])
        self.assertEqual(self.local.read_bytes(), saved)
        self.original.unlink()
        item = report(self.row, self.book.rechecks)
        self.assertEqual(item["check"]["state"], "open")
        self.assertEqual(item["local_check"]["state"], "stale")

    def test_a_new_run_of_the_same_method_needs_its_own_recheck(self):
        self.setup_note()
        self.assertEqual(self.replay(), 0)
        self.original.write_text(json.dumps(dict(json.loads(self.first), result="fail")))
        item = report(self.row, self.book.rechecks)
        self.assertEqual(item["local_check"]["state"], "stale")
        self.first = self.original.read_bytes()
        self.assertEqual(self.replay(), 0)
        item = report(self.row, self.book.rechecks)
        self.assertEqual(item["local_check"]["state"], "pass")
        self.assertNotIn("previous_state", item["local_check"])

    def test_replacement_during_recheck_never_reports_current_pass(self):
        self.setup_note()
        run = evidence._run

        def finish(*args):
            outcome = run(*args)
            self.original.write_text(json.dumps(dict(json.loads(self.first), result="fail")))
            return outcome

        with patch.object(evidence, "_run", finish):
            self.assertEqual(self.replay(), 1)
        self.assertEqual(report(self.row, self.book.rechecks)["local_check"]["state"], "stale")

    def test_rejects_receipt_change_during_review(self):
        self.setup_note()
        changed = dict(json.loads(self.first), result="fail")
        with self.assertRaisesRegex(ValueError, "during review"):
            self.replay(effect=lambda: self.original.write_text(json.dumps(changed)))
        self.assertEqual(self.calls.read_text(), "x")
        self.assertFalse(self.local.exists())

    def test_local_record_cannot_claim_a_thread(self):
        self.setup_note(bound=True)
        self.assertEqual(self.replay(), 0)
        data = dict(json.loads(self.local.read_bytes()), thread=self.row["binding"]["thread"])
        self.local.write_text(json.dumps(data))
        result = report(self.row, self.book.rechecks)
        self.assertEqual(result["local_check"]["state"], "invalid")
        self.assertEqual(result["check"]["state"], "pass")

    def test_deleted_while_reviewing(self):
        self.setup_note()
        with self.assertRaises(ValueError):
            self.replay(effect=lambda: self.book.discard(self.row, purge=True))
        self.assertFalse(self.local.exists())
        self.assertFalse(self.original.exists())
        self.assertEqual(self.calls.read_text(), "x")

    def test_only_one_local_runner_for_the_same_recording(self):
        self.setup_note()
        with evidence.reserve_recheck(self.root, self.row["id"]):
            with self.assertRaisesRegex(ValueError, "already running"):
                self.replay()
        self.assertEqual(self.calls.read_text(), "x")
        self.assertEqual(self.replay(), 0)
        self.assertEqual(self.calls.read_text(), "xx")

    def test_change_during_local_publication_stops_execution(self):
        self.setup_note()
        old_write = evidence._write
        for victim in (self.input, self.source, self.original):
            before = victim.read_bytes()

            def edit_after_claim(path, data, victim=victim, before=before):
                old_write(path, data)
                if path == self.local and data["result"] == "pending":
                    if victim == self.original:
                        victim.write_text(json.dumps(dict(json.loads(before), result="fail")))
                    else:
                        victim.write_text("726")

            with self.subTest(file=victim.name), patch.object(evidence, "_write", edit_after_claim):
                self.assertEqual(self.replay(), 1)
                self.assertEqual(report(self.row, self.book.rechecks)["local_check"]["state"], "stale")
                self.assertEqual(self.calls.read_text(), "x")
            victim.write_bytes(before)

    def test_fixed_inputs_must_match_note_at_recheck(self):
        self.setup_note()
        data = json.loads(self.first)
        del data["fixture_checks"]
        self.original.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "input selection"):
            self.replay()
        self.assertEqual(self.calls.read_text(), "x")
