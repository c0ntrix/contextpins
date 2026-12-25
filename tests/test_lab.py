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
