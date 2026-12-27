"""The terminal must keep one continuous paste intact without leaving the shell in raw mode."""

import io
import json
import os
import pty
import select
import signal
import subprocess
import sys
import termios
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from contextpins import inbox


class Terminal(unittest.TestCase):
    def draft(self, *chunks):
        output = io.StringIO()
        with patch.object(os, "read", side_effect=[*chunks, b"\x04"]), redirect_stdout(output):
            value = inbox._draft(0)
        return value, output.getvalue()

    def test_editor_handles_split_input_and_never_plays_back_escape_sequences(self):
        value, echo = self.draft(
            b"wrong\x15one wrong\x17right\x01\x05\x16\r",
            b"\ntwo \xe6\x9d",
            b"\xb1\x1b",
            b"[31mZ\x7f",
            b"\x1bO",
            b"D",
        )
        self.assertEqual(value, "one right\ntwo 東")
        self.assertNotIn("\x1b[31m", echo)

    def test_redraw_returns_to_the_first_displayed_row(self):
        with patch.object(os, "get_terminal_size", return_value=(8, 24)):
            self.assertEqual(inbox._redraw("abcdefgh"), "\r\x1b[K")
            self.assertEqual(inbox._redraw("abcdefghi"), "\r\x1b[1A\x1b[J")
            self.assertEqual(inbox._redraw("東京東京e\u0301"), "\r\x1b[1A\x1b[J")
            self.assertEqual(inbox._redraw("abcdefg東"), "\r\x1b[1A\x1b[J")

    def test_drain_invalid_or_oversized_input(self):
        for chunk in (b"bad\0input", b"x" * (inbox.MAX_NOTE + 2), b"\xff"):
            with (
                patch.object(os, "read", side_effect=[chunk, b"tail\n", b"\x04"]) as read,
                redirect_stdout(io.StringIO()),
                self.assertRaises(ValueError),
            ):
                inbox._draft(0)
            self.assertEqual(read.call_count, 3)

    def test_real_tty_at_the_byte_limit_and_after_cancel(self):
        start = (
            "from contextpins import inbox\n"
            "import json\n"
            "try: print('GOT',json.dumps(inbox._clean(inbox._type_note())))\n"
            "except KeyboardInterrupt: print('CANCELLED')\n"
        )
        body = "first line\n東京 · " + "x" * (inbox.MAX_NOTE - len("first line\n東京 · ".encode()))
        for cancel in (False, True):
            master, slave = pty.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, slave)
            flags = termios.tcgetattr(slave)
            with subprocess.Popen(
                [sys.executable, "-SB", "-c", start],
                cwd=Path(__file__).resolve().parents[1],
                env={"PATH": os.defpath, "LANG": "en_US.UTF-8"},
                stdin=slave,
                stdout=slave,
                stderr=slave,
            ) as child:
                out = bytearray()
                pending = body.encode() + b"\r\x04"
                deadline = time.monotonic() + 10
                started = False
                try:
                    while time.monotonic() < deadline:
                        read, write, _ = select.select(
                            [master], [master] if started and pending else [], [], 0.1
                        )
                        if read:
                            out.extend(os.read(master, 8192))
                            if not started and b"Ctrl+D" in out:
                                started = True
                                if cancel:
                                    child.send_signal(signal.SIGINT)
                                    pending = b""
                        if write:
                            pending = pending[os.write(master, pending[:128]) :]
                        if child.poll() is not None and not select.select([master], [], [], 0)[0]:
                            break
                    else:
                        self.fail("Timed out waiting for the terminal")
                finally:
                    if child.poll() is None:
                        child.kill()
                self.assertEqual(child.returncode, 0, bytes(out[-300:]))
            self.assertTrue(started)
            self.assertEqual(pending, b"")
            self.assertIn(b"CANCELLED" if cancel else b"GOT " + json.dumps(body).encode(), out)
            self.assertEqual(flags, termios.tcgetattr(slave))
