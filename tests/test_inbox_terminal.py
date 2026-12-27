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

    def test_pasted_timestamps_keep_typographic_spaces_without_accepting_hidden_controls(self):
        text = "09:14\u202fAM on 12\u00a0May · 1\u2009000\u3000件"
        draft, echo = self.draft(text.encode())
        self.assertEqual(inbox._clean(draft), text)
        self.assertIn(text, echo)
        for hidden in "\u2028\u2029\u200b\u202e\u2066\ufeff":
            with self.assertRaises(ValueError):
                inbox._clean("09:14" + hidden + "AM")
            with self.assertRaises(ValueError):
                self.draft(("09:14" + hidden + "AM").encode())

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

    def test_chat_picker_never_leaves_a_paste_for_the_next_prompt(self):
        start = (
            "from contextpins import inbox\n"
            "rows = [dict(code=i, suffix=i, started=0) for i in ('a', 'b')]\n"
            "try: result = inbox._type_note(rows)\n"
            "except KeyboardInterrupt: print('Interrupted by user')\n"
            "except ValueError as exc: print('REJECTED', exc)\n"
            "else: print('RESULT', (result[0]['code'], result[1]) if result else None)\n"
        )
        for chunks, expected in (
            ([b"wrong\rline two\rmore\r"], b"REJECTED"),
            ([b"\rline two\rmore\r"], b"RESULT None"),
            ([b"\x1b[20", b"0~2\r", b"line two\r\x1b[2", b"01~"], b"REJECTED"),
            ([b"\x1b[200~2\x1b[201~\rfact\x04"], b"RESULT ('b', 'fact')"),
            ([b"\x1b[200~2\r\n\x1b[201~\rfact\x04"], b"RESULT ('b', 'fact')"),
            ([b"\x1b[200~2\n\n\x1b[201~"], b"REJECTED"),
            ([b"2\r\x1b[200~row 1\r", b"row 2\x1b[20", b"1~\x04"], b"RESULT ('b', 'row 1\\nrow 2')"),
            ([b"2\r\x1b[200~part\x04", b"second half\r\x1b[201~"], b"REJECTED"),
            ([b"2\r\x1b[200~part\x03", b"second half\r\x1b[201~"], b"REJECTED"),
            ([b"1\r\x1b[200~part\x15rest\x1b[201~\x04"], b"REJECTED"),
            ([b"wrong\r" + b"fact\r" * 250], b"REJECTED"),
            ([b"1\r\x1b[200~ab\x1bcd\x1b[201~\x04"], b"REJECTED"),
            ([b"2\r\x1b[200~unfinished\x03\x04"], b"Paste interrupted"),
            ([b"\x1b[200~1"], b"Paste interrupted"),
            ([b"2\r\x1b[200~half"], b"Interrupted by user"),
        ):
            master, slave = pty.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, slave)
            flags = termios.tcgetattr(slave)
            with (
                self.subTest(chunks=chunks),
                subprocess.Popen(
                    [sys.executable, "-SB", "-c", start],
                    cwd=Path(__file__).resolve().parents[1],
                    env={"PATH": os.defpath, "LANG": "en_US.UTF-8"},
                    stdin=slave,
                    stdout=slave,
                    stderr=slave,
                ) as child,
            ):
                try:
                    out = b""
                    while b"Choose a chat" not in out:
                        self.assertTrue(select.select([master], [], [], 3)[0], out)
                        out += os.read(master, 8192)
                    for chunk in chunks[:-1]:
                        os.write(master, chunk)
                        with self.assertRaises(subprocess.TimeoutExpired):
                            child.wait(timeout=0.05)
                    os.set_blocking(master, False)
                    pending = chunks[-1]
                    if expected in (b"Paste interrupted", b"Interrupted by user"):
                        os.write(master, pending)
                        while b"Paste interrupted" not in out:
                            self.assertTrue(select.select([master], [], [], 3)[0], out)
                            out += os.read(master, 8192)
                        # Even a delayed tail belongs to this editor, never the shell.
                        with self.assertRaises(subprocess.TimeoutExpired):
                            child.wait(timeout=0.2)
                        pending = b"\x03" if expected == b"Interrupted by user" else b"TAIL\r\x1b[201~"
                    deadline = time.monotonic() + 3
                    while pending or child.poll() is None or select.select([master], [], [], 0)[0]:
                        self.assertLess(time.monotonic(), deadline, out)
                        readable, writable, _ = select.select(
                            [master], [master] if pending else [], [], 0.02
                        )
                        if readable:
                            out += os.read(master, 8192)
                        if writable:
                            pending = pending[os.write(master, pending[:256]) :]
                    self.assertIn(expected, out)
                    self.assertIn(b"\x1b[?2004h", out)
                    self.assertIn(b"\x1b[?2004l", out)
                    self.assertEqual(termios.tcgetattr(slave), flags)
                    # Model a shell's next read without executing any terminal input.
                    os.write(master, b"sentinel\r")
                    os.set_blocking(slave, False)
                    self.assertTrue(select.select([slave], [], [], 1)[0])
                    self.assertEqual(os.read(slave, 1024), b"sentinel\n")
                finally:
                    if child.poll() is None:
                        child.kill()

    def test_real_tty_at_the_byte_limit_and_after_cancel(self):
        start = (
            "from contextpins import inbox\n"
            "import json\n"
            "rows = [dict(code='a', suffix='a', started=0)]\n"
            "try: print('GOT',json.dumps(inbox._clean(inbox._type_note(rows)[1])))\n"
            "except KeyboardInterrupt: print('CANCELLED')\n"
        )
        body = "first line\n東京 · " + "x" * (inbox.MAX_NOTE - len("first line\n東京 · ".encode()))
        for cancel in (None, signal.SIGINT, signal.SIGTERM):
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
                                    child.send_signal(cancel)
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
            self.assertIn(b"\x1b[?2004l", out)
