"""Install the shipping command from the standalone plugin, with no checkout beside it."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from contextpins import VERSION, install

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
        self.command.parent.mkdir(mode=0o755, parents=True)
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

    def test_new_bin_is_updatable_even_with_a_group_sharing_umask(self):
        old = os.umask(0o002)
        try:
            self.invoke(*self.installer)
        finally:
            os.umask(old)
        self.assertEqual(self.command.parent.stat().st_mode & 0o022, 0)
        self.assertEqual(self.command.stat().st_mode & 0o022, 0)

    def test_shared_bin_blocks_new_and_matching_commands_before_staging(self):
        directory = self.command.parent
        directory.mkdir(parents=True)
        directory.chmod(0o775)
        self.assertIn("separate bin directory", self.invoke(*self.installer, ok=False))
        self.assertEqual(list(directory.iterdir()), [])
        other = self.home / "Other bin"
        self.invoke(*self.installer, other)
        with patch.object(tempfile, "NamedTemporaryFile") as stage:
            for existing in (False, True):
                if existing:
                    shutil.copy(other / "contextpins", self.command)
                for update in (False, True):
                    with self.subTest(existing=existing, update=update):
                        with self.assertRaisesRegex(OSError, "directory you own"):
                            install.install_plugin_command(directory, update=update)
            stage.assert_not_called()
        self.assertEqual(directory.stat().st_mode & 0o777, 0o775)
        self.assertEqual(self.command.read_bytes(), (other / "contextpins").read_bytes())
        self.assertEqual(list(directory.iterdir()), [self.command])

    def test_symlinked_bin_requires_a_separate_location(self):
        directory = self.command.parent
        directory.parent.mkdir(parents=True)
        other = self.home / "Other bin"
        directory.symlink_to(other, target_is_directory=True)
        self.assertIn("symlink", self.invoke(*self.installer, ok=False))
        self.assertFalse(other.exists())
        other.mkdir(mode=0o755)
        self.assertIn("symlink", self.invoke(*self.installer, ok=False))
        self.assertEqual(list(other.iterdir()), [])
        self.invoke(*self.installer, other)
        first = self.command.stat()
        for flags in ((), ("--update",)):
            error = self.invoke(*self.installer, *flags, ok=False)
            self.assertIn("symlink", error)
            self.assertIn("separate bin directory", error)
        self.assertTrue(directory.is_symlink())
        self.assertTrue(os.path.samestat(first, self.command.stat()))
        self.assertEqual(list(other.iterdir()), [other / "contextpins"])

    def test_bin_owned_by_someone_else_blocks_install(self):
        directory = self.command.parent
        directory.mkdir(mode=0o755, parents=True)
        with patch.object(os, "getuid", return_value=directory.stat().st_uid + 1):
            with self.assertRaisesRegex(OSError, "directory you own"):
                install.install_plugin_command(directory)
        self.assertEqual(list(directory.iterdir()), [])

    def test_shared_directories_stay_unchanged_on_update(self):
        old = self.previous()
        directory = self.command.parent
        directory.chmod(0o775)
        with self.assertRaisesRegex(OSError, "directory you own"):
            install.install_plugin_command(directory, update=True)
        self.assertEqual(directory.stat().st_mode & 0o777, 0o775)
        self.assertEqual(self.command.read_bytes(), old)
        self.assertEqual(list(directory.iterdir()), [self.command])

    def previous(self):
        old = b"previous helper"
        self.command.parent.mkdir(mode=0o755, parents=True)
        self.command.write_bytes(old)
        self.command.chmod(0o755)
        allowed = patch.object(install, "PREVIOUS_COMMANDS", {hashlib.sha256(old).hexdigest()})
        allowed.start()
        self.addCleanup(allowed.stop)
        return old

    def test_update_recognizes_exact_helpers_only_and_keeps_a_private_backup(self):
        old = self.previous()
        directory = self.command.parent
        with self.assertRaises(FileExistsError):
            install.install_plugin_command(directory)
        with patch("sys.stdout", io.StringIO()) as output:
            result = install.install_plugin_command(directory, update=True)
            stamp = result.stat()
            install.install_plugin_command(directory, update=True)
        self.assertTrue(os.path.samestat(stamp, result.stat()))
        self.assertEqual(self.invoke(result, "--version").strip(), VERSION)
        (backup,) = directory.glob(".contextpins-previous-*/contextpins")
        self.assertEqual(backup.read_bytes(), old)
        self.assertIn(str(backup), output.getvalue())
        self.assertEqual(backup.parent.stat().st_mode & 0o077, 0)
        with zipfile.ZipFile(result) as app:
            self.assertTrue(all(item.compress_type == zipfile.ZIP_STORED for item in app.infolist()))

    def test_short_flags_cannot_authorize_an_update(self):
        self.assertIn("unrecognized arguments", self.invoke(*self.installer, "--u", ok=False))
        self.assertFalse(self.command.exists())

    def test_both_installers_hold_the_same_lock_during_publication(self):
        import fcntl

        directory = self.command.parent
        link = os.link
        attempts = []

        def observe(source, dest, **kwargs):
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                attempts.append(dest)
            finally:
                os.close(fd)
            return link(source, dest, **kwargs)

        with patch.object(os, "link", side_effect=observe):
            install.install_plugin_command(directory)
            self.command.unlink()
            self.command.write_bytes(b"old")
            self.command.chmod(0o755)
            with (
                patch.object(install, "PREVIOUS_COMMANDS", {hashlib.sha256(b"old").hexdigest()}),
                patch("sys.stdout", io.StringIO()),
            ):
                install.install_plugin_command(directory, update=True)
        self.assertEqual(attempts, [self.command] * 3)

    def test_explicit_update_preserves_unknown_edited_and_linked_commands(self):
        old = self.previous()
        directory = self.command.parent
        self.command.write_bytes(b"edited")
        with self.assertRaises(FileExistsError):
            install.install_plugin_command(directory, update=True)
        self.assertEqual(self.command.read_bytes(), b"edited")
        self.command.write_bytes(old)
        os.link(self.command, self.home / "other")
        with self.assertRaises(FileExistsError):
            install.install_plugin_command(directory, update=True)
        self.command.unlink()
        self.command.symlink_to(self.home / "other")
        with self.assertRaises(FileExistsError):
            install.install_plugin_command(directory, update=True)
        self.assertTrue(self.command.is_symlink())
        self.assertEqual((self.home / "other").read_bytes(), old)
        self.assertEqual(list(directory.iterdir()), [self.command])

    def test_update_failure_restores_without_overwriting_a_newcomer(self):
        old = self.previous()
        directory = self.command.parent
        link = os.link

        def fail_publish(source, dest, **kwargs):
            if not self.command.exists() and Path(source).parent == directory:
                raise OSError("failed publish")
            return link(source, dest, **kwargs)

        with (
            patch.object(os, "link", side_effect=fail_publish),
            self.assertRaisesRegex(OSError, "failed publish"),
        ):
            install.install_plugin_command(directory, update=True)
        self.assertEqual(self.command.read_bytes(), old)
        self.assertEqual(list(directory.iterdir()), [self.command])

        def claim(source, dest, **kwargs):
            if not self.command.exists():
                self.command.write_bytes(b"another program")
            return link(source, dest, **kwargs)

        with (
            patch.object(os, "link", side_effect=claim),
            self.assertRaisesRegex(OSError, "backup") as caught,
        ):
            install.install_plugin_command(directory, update=True)
        self.assertEqual(self.command.read_bytes(), b"another program")
        (backup,) = directory.glob(".contextpins-previous-*/contextpins")
        self.assertIn(str(backup), str(caught.exception))
        self.assertEqual(backup.read_bytes(), old)

    def test_update_never_replaces_a_different_file_moved_into_the_backup(self):
        self.previous()
        directory = self.command.parent
        rename = os.rename

        def swap(source, dest):
            self.command.unlink()
            self.command.write_bytes(b"recent replacement")
            return rename(source, dest)

        with patch.object(os, "rename", side_effect=swap), self.assertRaisesRegex(OSError, "changed"):
            install.install_plugin_command(directory, update=True)
        self.assertEqual(self.command.read_bytes(), b"recent replacement")
        self.assertEqual(list(directory.iterdir()), [self.command])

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
        self.assertIn('"$HOME/.local/bin/contextpins" --to ' + task, receipt)
        self.assertIn("Waiting", self.invoke(self.command, "--list", receipt.split()[1]))
        result = json.loads(hook("PostToolUse"))["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(json.loads(result.splitlines()[-1]), {"untrusted_text": [note]})
        self.assertEqual(hook("PostToolUse"), "")
        self.assertEqual(hook("Stop"), "")
        self.assertIn("Offered", self.invoke(self.command, "--list"))
        self.assertEqual(list(self.project.iterdir()), [])
