"""Install the shipping command from the standalone plugin, with no checkout beside it."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from contextpins import VERSION

ROOT = Path(__file__).resolve().parents[1]


class InstallCommand(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = self.home = Path(temp.name).resolve()
        self.project = home / "Test project"
        self.project.mkdir()
        self.plugin = home / "Plugin cache" / "contextpins"
        self.plugin.mkdir(parents=True)
        for name in ("__init__.py", "install.py", "inbox.py", "panel.py", "panel.js", "LICENSE"):
            shutil.copyfile(ROOT / "contextpins" / name, self.plugin / name)
        self.command = home / ".local/bin/contextpins"
        self.installer = [sys.executable, "-ISB", self.plugin / "install.py"]
        self.env = {
            "PATH": os.pathsep.join((str(Path(sys.executable).parent), os.environ["PATH"])),
            "HOME": str(home),
            "LANG": "en_US.UTF-8",
        }

    def invoke(self, *args, data="", ok=True):
        result = subprocess.run(
            args,
            cwd=self.project,
            env=self.env,
            input=data,
            encoding="utf-8",
            capture_output=True,
            timeout=10,
        )
        self.assertNotIn("Traceback", result.stderr)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout
        self.assertNotEqual(result.returncode, 0)
        return result.stderr

    def test_build_twice_offline_then_use_without_the_plugin(self):
        self.assertIn(str(self.command), self.invoke(*self.installer))
        first = self.command.stat()
        self.assertIn(str(self.command), self.invoke(*self.installer))
        self.assertTrue(os.path.samestat(first, self.command.stat()))
        alt = self.home / "Other bin"
        self.invoke(*self.installer, alt)
        self.assertTrue(os.access(self.command, os.X_OK))
        self.assertEqual(self.command.read_bytes(), (alt / "contextpins").read_bytes())
        self.assertEqual(list(alt.iterdir()), [alt / "contextpins"])
        shutil.rmtree(self.plugin)
        with zipfile.ZipFile(self.command) as archive:
            self.assertCountEqual(
                archive.namelist(),
                [
                    "LICENSE",
                    "__main__.py",
                    "contextpins/__init__.py",
                    "contextpins/inbox.py",
                    "contextpins/panel.py",
                    "contextpins/panel.js",
                ],
            )
            self.assertEqual(archive.read("LICENSE"), (ROOT / "LICENSE").read_bytes())
        manifest = ROOT / "contextpins/.codex-plugin/plugin.json"
        self.assertEqual(self.invoke(self.command, "--version").strip(), VERSION)
        self.assertEqual(json.loads(manifest.read_text())["version"], VERSION)
        self.assertIn("No active turns", self.invoke(self.command, "--list"))
        self.assertNotIn("recorder", self.invoke(self.command, "--help"))
        self.assertFalse((self.home / ".local/state/contextpins/inbox.sqlite3").exists())
        self.assertEqual(list(self.project.iterdir()), [])

    def test_never_replace_existing_commands_or_follow_final_symlink(self):
        self.command.parent.mkdir(parents=True)
        self.command.write_bytes(b"reserved")
        self.assertIn("Already exists", self.invoke(*self.installer, ok=False))
        self.assertEqual(self.command.read_bytes(), b"reserved")
        self.command.unlink()
        self.command.symlink_to(self.project / "other")
        self.assertIn("Already exists", self.invoke(*self.installer, ok=False))
        self.assertTrue(self.command.is_symlink())
        self.assertFalse((self.project / "other").exists())
        self.assertEqual(list(self.command.parent.iterdir()), [self.command])

    def test_reuse_requires_an_owner_controlled_regular_executable(self):
        self.invoke(*self.installer)
        self.command.chmod(0o644)
        self.assertIn("Already exists", self.invoke(*self.installer, ok=False))
        self.command.chmod(0o777)
        self.assertIn("Already exists", self.invoke(*self.installer, ok=False))
        self.command.chmod(0o755)
        os.link(self.command, self.home / "alias")
        self.assertIn("Already exists", self.invoke(*self.installer, ok=False))
        self.assertEqual(list(self.command.parent.iterdir()), [self.command])

    def test_incomplete_plugin_does_not_publish_a_command(self):
        (self.plugin / "panel.js").unlink()
        self.assertIn("panel.js", self.invoke(*self.installer, ok=False))
        self.assertFalse(self.command.exists())

    def test_installed_command_sends_to_the_hook_from_that_plugin(self):
        self.invoke(*self.installer)

        def hook(name):
            body = json.dumps(
                dict(
                    hook_event_name=name,
                    session_id="session-019000",
                    thread_id="session-019000",
                    turn_id="turn-000001",
                    kind="sampling",
                    cwd=str(self.project),
                )
            )
            return self.invoke(
                sys.executable, "-ISB", self.plugin / "inbox.py", "hook", name, data=body
            )

        self.assertEqual(hook("PreModelRequest"), "")
        task = self.invoke(self.command, "--list").split()[1]
        note = 'One clock uses "UTC−5".\nThe other uses UTC.'
        receipt = self.invoke(self.command, "--to", task, data=note)
        self.assertIn("Waiting", receipt)
        self.assertIn('"$HOME/.local/bin/contextpins" --withdraw', receipt)
        result = json.loads(hook("PostToolUse"))["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(json.loads(result.splitlines()[-1]), {"untrusted_text": [note]})
        self.assertEqual(hook("PostToolUse"), "")
        self.assertEqual(hook("Stop"), "")
        self.assertIn("Offered", self.invoke(self.command, "--list"))
        self.assertEqual(list(self.project.iterdir()), [])
