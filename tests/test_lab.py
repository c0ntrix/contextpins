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
