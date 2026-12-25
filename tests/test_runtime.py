"""A compaction trial restarts the server in the same synthetic workspace."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab.runtime import provision

URL = "http://127.0.0.1:9/v1"


class RuntimeRestart(unittest.TestCase):
    def setUp(self):
        trial = tempfile.TemporaryDirectory()
        self.addCleanup(trial.cleanup)
        self.root = Path(trial.name).resolve()

    def tools(self, binary=None):
        env = provision(self.root, URL, binary)
        return Path(env["PATH"].split(os.pathsep)[0])

    def test_restart_preserves_history_and_rebuilds_config_and_path(self):
        first = self.tools()
        history = self.root / "codex/history.jsonl"
        history.write_text("fixture\n")
        config = self.root / "codex/config.toml"
        original = config.read_text()
        config.write_text("temporary_setting=true\n" + original)
        (first / "python3").unlink()
        (first / "python3").symlink_to(self.root / "unexpected")
        (first / "sh").touch()

        second = self.tools()
        self.assertEqual(history.read_text(), "fixture\n")
        self.assertEqual(config.read_text(), original)
        self.assertEqual(second.stat().st_mode & 0o077, 0)
        self.assertEqual(list(second.iterdir()), [second / "python3"])
        self.assertTrue((second / "python3").samefile(sys.executable))

    def test_repeated_node_launcher_then_native_launch(self):
        launcher = self.root / "codex.js"
        launcher.write_text("#!/usr/bin/env node\n")
        node = self.root / "node"
        node.touch(mode=0o700)
        with patch.dict(os.environ, {"PATH": str(self.root)}):
            for _ in range(2):
                self.assertTrue((self.tools(launcher) / "node").samefile(node))
            self.assertFalse((self.tools() / "node").exists())

    def test_linked_state_directories_are_rejected(self):
        other = self.root / "other"
        other.mkdir()
        for name in (".", "work", "home", "codex", "tmp"):
            with self.subTest(directory=name), tempfile.TemporaryDirectory(dir=self.root) as tmp:
                root = Path(tmp) / "trial"
                if name != ".":
                    root.mkdir()
                (root / name).symlink_to(other, target_is_directory=True)
                with self.assertRaisesRegex(ValueError, "symlink"):
                    provision(root, URL)
                self.assertEqual(list(other.iterdir()), [])

    def test_restart_does_not_write_through_config_links(self):
        self.tools()
        config = self.root / "codex/config.toml"
        other = self.root / "other"
        other.write_text("untouched")
        for link in (os.symlink, os.link):
            with self.subTest(link=link.__name__):
                config.unlink()
                link(other, config)
                self.tools()
                self.assertEqual(other.read_text(), "untouched")
                self.assertIn(URL, config.read_text())
