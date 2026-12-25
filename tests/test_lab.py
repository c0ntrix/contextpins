import unittest

from lab.fixture import count_note
from lab.scenarios import CASES


class Controls(unittest.TestCase):
    def test_only_real_user_input(self):
        items = [
            {"role": "user", "content": [{"type": "input_text", "text": "Remember Q"}]},
            {"role": "assistant", "content": "Q"},
            {"role": "developer", "content": "Q"},
            {"type": "function_call_output", "output": "Q"},
        ]
        self.assertEqual(count_note(items, "Q"), 1)
        self.assertEqual(count_note(items * 2, "Q"), 2)
        self.assertEqual(count_note(items + [{"role": "user", "content": "QQ"}], "Q"), 3)

    def test_independent_oracles(self):
        for case in CASES.values():
            with self.subTest(case=case.name):
                self.assertEqual(case.holdouts(b"def version(): return 1"), (False, False))
                self.assertEqual(case.holdouts(case.solution(False).encode()), (True, False))
                self.assertEqual(case.holdouts(case.solution(True).encode()), (True, True))

    def test_exit_zero_before_assertions_never_means_pass(self):
        for case in CASES.values():
            for source in (b"raise SystemExit(0)", b"import unittest\nunittest.main()"):
                with self.subTest(case=case.name, source=source):
                    self.assertEqual(case.holdouts(source), (False, False))

    def test_receipt_can_pass_without_covering_the_requirement(self):
        import tempfile
        from pathlib import Path
        from textwrap import dedent
        from uuid import uuid4

        from contextpins.evidence import record

        for case in CASES.values():
            with self.subTest(case=case.name), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp).resolve()
                code = case.weak_solution()
                (project / "subject.py").write_text(code)
                (project / "test_change.py").write_text(dedent(case.visible_test))
                result = record(
                    project, str(uuid4()), "test_change.Change.test_requirement", ["subject.py"]
                )
                self.assertEqual(result["state"], "pass")
                self.assertEqual(case.holdouts(code.encode()), (True, False))


class BenchmarkAudit(unittest.TestCase):
    def test_each_published_codex_run_and_timing(self):
        from lab.summarize import BUILDS, HERE, audit, read

        for build in BUILDS:
            with self.subTest(version=build):
                audit(read(HERE / "results" / f"codex-{build}.jsonl"), repeat=6, build=build)

    def test_anomalies_cannot_hide_behind_an_empty_problem_list(self):
        from lab.summarize import HERE, audit, read

        rows = [r for r in read(HERE / "results/codex-178.jsonl") if r["repeat"] == 0]
        audit(rows, repeat=1)
        with self.assertRaises(ValueError):
            audit(rows[:-1] + [rows[0]], repeat=1)
        with self.assertRaisesRegex(ValueError, "Server version"):
            audit(rows, repeat=1, build="180")
        index = next(i for i, row in enumerate(rows) if row["kind"] == "contextpins")
        for change in (
            dict(copies=[0, 1, 2]),
            dict(copies=[0, 0, 1]),
            dict(accepts=[]),
            dict(step=["start"]),
            dict(target=False),
            dict(same_thread=False),
            dict(first_goal=False),
            dict(goal_present=[True, False, True]),
            dict(extra=False),
            dict(after_edit="pass"),
            dict(note_ms=float("nan")),
            dict(note_ms=rows[index]["ack_ms"]),
            dict(release_to_next_ms=rows[index]["note_ms"] + 1),
            dict(elapsed_ms=rows[index]["note_ms"] + 1, selection_ms=2),
            dict(goal_present=[True, "false", True]),
            dict(note_chars=1),
            dict(wire_chars=rows[index]["note_chars"]),
            dict(user_items=3),
            dict(turns_by_request=[1, 2, 2]),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                altered = rows.copy()
                altered[index] = dict(rows[index], **change)
                audit(altered, repeat=1)

    def test_build_files_cannot_repeat_the_same_observation(self):
        import sys
        from unittest.mock import patch

        from lab import summarize

        rows = summarize.read(summarize.HERE / "results/codex-178.jsonl")
        with (
            patch.object(sys, "argv", ["lab.summarize"]),
            patch.object(summarize, "read", return_value=rows),
        ):
            with self.assertRaisesRegex(ValueError, "Duplicate trial across builds"):
                summarize.main()
