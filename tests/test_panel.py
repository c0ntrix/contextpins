"""Verify the optional macOS panel without displaying a window."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from contextpins import panel

PROJECT = Path("/test/Export")
ROWS = [
    dict(suffix="aa0022bb", started=1234, code="01020304", id="private-id-A"),
    dict(suffix="b900daef", started=1234, code="09080706", id="private-id-B"),
]


class Panel(unittest.TestCase):
    def answer(self, data, status=0):
        response = SimpleNamespace(returncode=status, stdout=json.dumps(data))
        with (
            patch.object(sys, "platform", "darwin"),
            patch.object(panel.subprocess, "run", return_value=response) as call,
        ):
            result = panel.compose(PROJECT, ROWS)
        return result, call.call_args

    def test_exact_choice_and_no_note_argument(self):
        message = '42° "north"\nUTC'
        answer, (args, kwargs) = self.answer({"index": 1, "text": message})
        self.assertEqual(answer, (ROWS[1], message))
        self.assertNotIn(message, str(args))
        self.assertNotIn("private-id", kwargs["input"])
        self.assertEqual(json.loads(kwargs["input"])["project"], "/test/Export")
        self.assertEqual(args[0][0], "/usr/bin/osascript")
        self.assertIn("b900daef", json.loads(kwargs["input"])["tasks"][1]["label"])
        self.assertEqual(kwargs["capture_output"], True)

    def test_cancel_or_missing_target_never_selects_another_turn(self):
        self.assertIsNone(self.answer(None)[0])
        for index in (-1, 2, "0", True, None):
            with self.assertRaises(ValueError):
                self.answer({"index": index, "text": "Test"})
        with self.assertRaises(ValueError):
            self.answer(None, status=1)

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_javascript_validates_modal_responses_without_showing_ui(self):
        path = Path(panel.__file__).with_name("panel.js")
        command = (
            'ObjC.import("Foundation");'
            "const raw = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;"
            "const source = ObjC.unwrap($.NSString.alloc.initWithDataEncoding(raw, $.NSUTF8StringEncoding));"
            'const submit = new Function(source + "\\nreturn submit;")();'
            """
            function check(buttons, choice, text, expected, message) {
                const sheet = {
                    alert: {get runModal() {
                        if (!buttons.length) throw Error("Unexpected dialog retry");
                        return buttons.shift();
                    }},
                    choice: {indexOfSelectedItem: choice},
                    note: {string: $(text)}, help: {}
                };
                const result = submit(sheet, {tasks: [{}, {}], maxBytes: 4});
                if (result !== JSON.stringify(expected)) throw Error(result);
                if (message && !sheet.help.stringValue.includes(message)) throw Error(message);
            }
            check(["1000"], 2, "café".slice(1), {index: 1, text: "afé"});
            check([1001], 1, "note", null);
            check([1000, 1001], 0, "note", null, "Choose");
            check([1000, 1001], 2, "  ", null, "Write");
            check([1000, 1001], 1, "ééé", null, "UTF-8");
            """
        )
        subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", command],
            input=path.read_bytes(),
            check=True,
            capture_output=True,
            timeout=10,
        )
