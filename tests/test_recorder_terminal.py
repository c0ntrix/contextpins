"""The optional recorder accepts one line without handing a paste back to the shell."""

import os
import select
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from pathlib import Path

from contextpins.notes import Book

ENTRY = Path(__file__).resolve().parents[1] / "run"


class RecorderTerminal(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        base = Path(area.name).resolve()
        self.root = base / "work"
        self.root.mkdir()
        self.state = base / "state"
        self.env = {
            "HOME": str(base),
            "CONTEXTPINS_HOME": str(self.state),
            "LANG": "en_US.UTF-8",
            "PATH": os.defpath,
        }
        self.command = [sys.executable, "-ISB", ENTRY, "paste"]

    def terminal(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        return master, slave

    def enter(self, data, expected):
        master, slave = self.terminal()
        flags = termios.tcgetattr(slave)
        with subprocess.Popen(
            self.command, cwd=self.root, env=self.env, stdin=slave, stdout=slave, stderr=slave
        ) as child:
            output = bytearray()
            deadline = time.monotonic() + 10
            os.set_blocking(master, False)
            try:
                while child.poll() is None or select.select([master], [], [], 0)[0]:
                    self.assertLess(time.monotonic(), deadline, output[-300:])
                    ready = data and "Context › ".encode() in output
                    read, write, _ = select.select([master], [master] if ready else [], [], 0.02)
                    if read:
                        output.extend(os.read(master, 8192))
                    if write:
                        data = data[os.write(master, data[:256]) :]
            finally:
                if child.poll() is None:
                    child.kill()
        self.assertFalse(data, output)
        self.assertEqual(child.returncode, expected, output)
        self.assertEqual(termios.tcgetattr(slave), flags)
        self.assertIn(b"\x1b[?2004h", output)
        self.assertIn(b"\x1b[?2004l", output)
        # Model the shell's next read without starting a shell.
        os.write(master, b"sentinel\r")
        self.assertTrue(select.select([slave], [], [], 1)[0])
        self.assertEqual(os.read(slave, 1024), b"sentinel\n")

    def test_multiline_paste_neither_records_the_first_line_nor_leaks_the_tail(self):
        for data in (b"first\rsecond\r", b"\x1b[200~first\rsecond\r\x1b[201~"):
            with self.subTest(data=data):
                self.enter(data, 2)
                self.assertFalse(self.state.exists())

    def test_cancel_does_not_save_a_partial_note(self):
        self.enter(b"partial\x03", 130)
        self.assertFalse(self.state.exists())

    def test_enter_accepts_a_full_single_line(self):
        text = "東京" + "x" * (4096 - len("東京".encode()))
        self.enter(b"\x1b[200~" + text.encode() + b"\x1b[201~\r", 0)
        with Book(self.state) as book:
            self.assertEqual([row["text"] for row in book.items(self.root)], [text])

    def test_piped_input_stays_plain(self):
        result = subprocess.run(
            self.command,
            cwd=self.root,
            env=self.env,
            input=b"A fact.\n",
            capture_output=True,
            timeout=10,
            check=True,
        )
        self.assertIn(b"A fact.", result.stdout)
        self.assertNotIn(b"\x1b", result.stdout + result.stderr)

    def test_piped_receipt_keeps_target_details_visible_before_entry(self):
        start = """
import sys
sys.path.insert(0, sys.argv.pop(1))
count = int(sys.argv.pop(1))
from contextpins import cli
from contextpins.transport import Target, _identity
def discover(root, *args, **kwargs):
    return [Target(str(root), _identity(root), "fake", "fake", f"chat-{i}", f"turn-{i}", 1)
            for i in range(1, count + 1)]
cli.session.discover = discover
sys.exit(cli.main())
"""

        def through(fd, prompt):
            output = bytearray()
            while prompt not in output:
                self.assertTrue(select.select([fd], [], [], 5)[0], output)
                output.extend(os.read(fd, 8192))
            return output.partition(prompt)[0]

        for count in (1, 2):
            master, slave = self.terminal()
            cmd = [sys.executable, "-ISB", "-c", start, ENTRY.parent, str(count), "note", "--draft"]
            with (
                self.subTest(count=count),
                subprocess.Popen(
                    cmd, cwd=self.root, env=self.env, stdin=slave, stderr=slave, stdout=subprocess.PIPE
                ) as child,
            ):
                try:
                    if count == 2:
                        choices = through(master, b"Choose the matching thread")
                        self.assertIn(b"Thread chat-1", choices)
                        self.assertIn(b"Thread chat-2", choices)
                        os.write(master, b"2\r")
                    context = through(master, "Context › ".encode())
                    self.assertIn(str(self.root).encode(), context)
                    self.assertIn(f"Thread chat-{count}".encode(), context)
                    os.write(master, b"private draft\x03" if count == 1 else b"UTC\r")
                    through(master, b"\x1b[?2004l")
                    receipt, _ = child.communicate(timeout=5)
                    if count == 1:
                        self.assertEqual(child.returncode, 130)
                        self.assertEqual(receipt, b"")
                        self.assertFalse(self.state.exists())
                    else:
                        self.assertEqual(child.returncode, 0)
                        self.assertIn(b"Local draft.", receipt)
                        self.assertNotIn(b"\x1b", receipt)
                        with Book(self.state) as book:
                            (row,) = book.items(self.root)
                            self.assertEqual(row["binding"]["thread"], "chat-2")
                finally:
                    if child.poll() is None:
                        child.kill()

    def test_no_interactive_echo_to_redirected_outputs(self):
        master, slave = self.terminal()
        flags = termios.tcgetattr(slave)
        with subprocess.Popen(
            self.command,
            cwd=self.root,
            env=self.env,
            stdin=slave,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as child:
            try:
                # If an editor opens, a cancelled draft must still stay out of both files.
                self.assertTrue(select.select([child.stderr], [], [], 5)[0])
                os.write(master, b"private draft\x03")
                output, diagnostic = child.communicate(timeout=5)
            finally:
                if child.poll() is None:
                    child.kill()
        self.assertEqual(child.returncode, 2)
        self.assertIn(b"terminal", diagnostic)
        self.assertNotIn(b"private draft", output + diagnostic)
        self.assertNotIn(b"\x1b", output + diagnostic)
        self.assertEqual(termios.tcgetattr(slave), flags)
        self.assertFalse(self.state.exists())
