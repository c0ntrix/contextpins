"""The isolated demo uses its own interpreter choices without importing the user's PATH."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab.runtime import provision


class DemoLaunchers(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.bin = self.root / "host bin"
        self.bin.mkdir()
        self.env = patch.dict(os.environ, {"PATH": f".::{self.bin}", "UNRELATED": "1"}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def script(self, name, contents):
        path = self.bin / name
        path.write_text(contents, encoding="utf-8")
        path.chmod(0o700)
        return path

    def test_npm_wrapper_gets_node_and_invoking_python_only(self):
        binary = self.script("codex", "#!/usr/bin/env node\n")
        self.script("node", "#!/bin/sh\nexec python3 -IB -c 'import sys; print(sys.executable)'\n")
        self.script("python3", "#!/bin/sh\nexit 87\n")
        env = provision(self.root, "http://127.0.0.1:9/v1", binary)
        self.assertNotIn(str(self.bin), env["PATH"])
        self.assertNotIn("UNRELATED", env)
        run = subprocess.run(
            [binary],
            env=env,
            cwd=self.root / "work",
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        self.assertTrue(Path(run.stdout.strip()).samefile(sys.executable))

    def test_native_launcher_does_not_import_host_node(self):
        binary = self.script("codex", "#!/bin/sh\nexit 0\n")
        self.script("node", "#!/bin/sh\nexit 88\n")
        env = provision(self.root, "http://127.0.0.1:9/v1", binary)
        first = Path(env["PATH"].split(os.pathsep)[0])
        self.assertEqual(list(first.iterdir()), [first / "python3"])
        self.assertTrue((first / "python3").samefile(sys.executable))

    def test_missing_node_is_actionable(self):
        binary = self.script("codex", "#!/usr/bin/env -S node\n")
        with self.assertRaisesRegex(RuntimeError, "Node.js"):
            provision(self.root, "http://127.0.0.1:9/v1", binary)

    def test_ambiguous_path_fails_closed(self):
        root = self.root / "work:other"
        root.mkdir()
        with self.assertRaisesRegex(ValueError, "temporary directory"):
            provision(root, "http://127.0.0.1:9/v1")
