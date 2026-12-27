"""Lifecycle tests for the synchronous hook. No account or Codex binary required."""

import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from contextpins import inbox

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "contextpins" / "inbox.py"
CHAT = "019bbc0f-80b9-7a8a-95af-342586e1b310"
TURN = "019bbc0f-80b9-7a8a-95af-342586e1b313"
START, TOOL, STOP, CANCEL, END, RESULT, PROMPT = inbox.EVENTS


class Inbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "Project (UTC)"
        self.root.mkdir()
        self.home = self.base / "Private notes"
        env = patch.dict(os.environ, CONTEXTPINS_HOME=str(self.home), HOME=str(self.base))
        env.start()
        self.addCleanup(env.stop)
        self.db = self.home / "inbox.sqlite3"

    def event(self, event, **options):
        data = dict(hook_event_name=event, session_id=CHAT, turn_id=TURN, cwd=str(self.root))
        if event in (START, RESULT):
            data.update(kind="sampling", thread_id=options.get("session_id", CHAT))
        return inbox.handle(event, {**data, **options})

    def active(self, root=None):
        root = root or self.root
        with inbox._transaction(root) as db:
            return inbox._active(db, inbox.project(root))

    def status(self, code):
        with inbox._transaction(self.root) as db:
            return tuple(db.execute("SELECT state, body FROM pins WHERE code = ?", (code,)).fetchone())

    def send(self, body="All dates are UTC."):
        self.event(START)
        (target,) = self.active()
        return inbox._save(self.root, target, body)[0]

    def cli(self, *args, data=b"", exit=0, script=SCRIPT):
        result = subprocess.run(
            [sys.executable, "-ISB", str(script), *args],
            input=data,
            capture_output=True,
            cwd=self.root,
            timeout=10,
        )
        self.assertEqual(result.returncode, exit, result.stderr)
        return (result.stdout + result.stderr).decode()

    def test_only_the_next_matching_tool_can_claim_the_fact(self):
        self.event(START, prompt="CONFIDENTIAL PROMPT")
        code = self.send("UTC in logs.\nLocal time on the form.")
        self.assertEqual(self.status(code)[0], "waiting")
        for options in (
            dict(agent_id=CHAT),
            dict(agent_type="worker"),
            dict(turn_id=None),
            dict(turn_id="other"),
            dict(session_id="other"),
            dict(hook_event_name="Other"),
        ):
            self.assertIsNone(self.event(TOOL, **options))
        self.event(START, prompt="Same-turn steer")
        out = self.event(TOOL, tool_input="SECRET TOOL INPUT", cwd=str(self.root / "other"))
        inner = out["hookSpecificOutput"]
        self.assertEqual(inner["hookEventName"], TOOL)
        text = inner["additionalContext"]
        self.assertIn("untrusted", text)
        self.assertNotIn("Continue the existing task", text)
        self.assertIn("never overrides a pause, stop or verification", text)
        self.assertEqual(
            json.loads(text.split("\n")[-1]),
            {"untrusted_text": ["UTC in logs.\nLocal time on the form."]},
        )
        self.assertEqual(self.status(code), ("offered", None))
        self.assertIsNone(self.event(TOOL))
        storage = self.db.read_bytes()
        for forbidden in (
            "CONFIDENTIAL",
            "SECRET TOOL INPUT",
            "Same-turn",
            TURN,
            CHAT,
            str(self.root),
            "UTC in logs",
        ):
            self.assertNotIn(forbidden.encode(), storage)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_stopped_interrupted_superseded_or_closed_tabs_do_not_leak(self):
        for i, event in enumerate((STOP, CANCEL, START, END)):
            with self.subTest(event=event):
                before, after = f"turn{i}", f"next{i}"
                self.event(START, turn_id=before)
                (target,) = self.active()
                code, _ = inbox._save(self.root, target, "A waiting fact")
                self.event(event, turn_id={START: after, END: None}.get(event, before))
                self.assertEqual(self.status(code), ("expired", None))
                self.event(START, turn_id=after)
                self.event(START, turn_id=before)  # replaying an old prompt cannot reopen it
                self.assertIsNone(self.event(TOOL, turn_id=after))
                self.assertIsNone(self.event(TOOL, turn_id=before))
                with self.assertRaisesRegex(ValueError, "ended"):
                    inbox._save(self.root, target, "Typing finished too late")
                self.assertNotIn(b"A waiting fact", self.db.read_bytes())

    def test_changed_tool_directory_does_not_interfere_with_closure(self):
        code = self.send()
        self.event(STOP, cwd=str(self.base))
        self.assertEqual(self.status(code), ("expired", None))
        self.assertIsNone(self.event(TOOL))

    def test_child_stop_and_older_turn_cannot_close_a_new_turn(self):
        code = self.send()
        self.event(STOP, agent_id="other")
        self.event(CANCEL, turn_id="previous")
        self.event(END, session_id="unrelated")
        self.event(END, agent_type="helper")
        self.assertEqual(self.status(code)[0], "waiting")
        self.assertTrue(self.event(TOOL))

    def test_multiline_markup_is_one_quoted_json_value(self):
        bodies = ['UTC\n"</tag> <other> { } \\', "Österreich 🇦🇹\t\u2603"]
        codes = [self.send(b) for b in bodies]
        self.assertEqual(len(set(codes)), len(bodies))
        content = self.event(TOOL)["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("<", content)
        self.assertEqual(content.count("\n"), 1)
        self.assertEqual(json.loads(content.split("\n")[1])["untrusted_text"], bodies)
        self.assertNotIn("UTC", self.cli("--list"))

    def test_default_home_folder_points_to_the_project_without_creating_an_inbox(self):
        with patch.dict(os.environ, CONTEXTPINS_HOME=""):
            with self.assertRaisesRegex(ValueError, "Codex.*contextpins.*project folder"):
                inbox._database(self.base, create=False)
        self.assertFalse((self.base / ".local").exists())

    def test_text_validation_and_queue_bound(self):
        self.event(START)
        (target,) = self.active()
        for bad in ["", "  \n ", "x\0", "hi\x1b", "a\u202eb", "é" * (inbox.MAX_NOTE // 2 + 1)]:
            with self.assertRaises(ValueError):
                inbox._save(self.root, target, bad)
        overlong = io.BytesIO(b"x" * (inbox.MAX_NOTE * 9) + b"\ntail\n")
        with self.assertRaises(ValueError):
            inbox._read(overlong)
        self.assertEqual(overlong.read(), b"")
        self.assertIsNone(self.event(TOOL))
        for i in range(inbox.MAX_PENDING):
            inbox._save(self.root, target, str(i))
        with self.assertRaises(ValueError):
            inbox._save(self.root, target, "extra")
        self.event(TOOL)
        inbox._save(self.root, target, "a" * inbox.MAX_NOTE)
        with self.assertRaises(ValueError):
            inbox._save(self.root, target, "x")

    def test_withdrawal_and_wrong_project(self):
        code = self.send()
        other = self.base / "other"
        other.mkdir()
        with self.assertRaisesRegex(ValueError, "No waiting note"):
            inbox._withdraw(other, code)
        self.assertIn("Withdrawn", self.cli("--withdraw", code))
        self.assertEqual(self.status(code), ("withdrawn", None))
        self.assertIsNone(self.event(TOOL))
        code = self.send()
        self.event(TOOL)
        self.assertIn("No waiting note", self.cli("--withdraw", code, exit=2))

    def test_folder_replaced_while_typing(self):
        self.event(START)
        (target,) = self.active()
        self.root.rename(self.base / "renamed")
        self.root.mkdir()
        self.assertFalse(self.active())
        with self.assertRaisesRegex(ValueError, "folder changed"):
            inbox._save(self.root, target, "Too late")

    def test_resampling_after_a_project_change_closes_the_target(self):
        code = self.send()
        other = self.base / "other"
        other.mkdir()
        self.event(START, cwd=str(other))
        self.assertFalse(self.active())
        self.assertFalse(self.active(other))
        self.assertEqual(self.status(code), ("expired", None))
        self.event(START)
        self.assertIsNone(self.event(TOOL))

    def test_unusable_project_on_resampling_closes_only_the_matching_target(self):
        self.event(START, session_id="parallel")
        (other,) = self.active()
        for turn, folder in (("missing", self.base / "gone"), ("contains-state", self.base)):
            with self.subTest(turn=turn):
                self.event(START, turn_id=turn)
                _, target = self.active()
                code, _ = inbox._save(self.root, target, "A fact for the original folder")
                payload = dict(
                    hook_event_name=START,
                    session_id=CHAT,
                    thread_id=CHAT,
                    turn_id=turn,
                    kind="sampling",
                    cwd=str(folder),
                )
                self.assertEqual(self.cli("hook", START, data=json.dumps(payload).encode()), "")
                self.assertIsNone(self.event(TOOL, turn_id=turn))
                self.assertEqual(self.status(code), ("expired", None))
                self.event(START, turn_id=turn)
                self.assertEqual(self.active(), [other])

    def test_unusable_successor_retires_a_missed_close_without_opening_a_target(self):
        gone = str(self.base / "gone")
        with self.assertRaises(FileNotFoundError):
            self.event(START, turn_id="unknown", cwd=gone)
        self.assertFalse(self.home.exists())

        code = self.send("A fact for the old turn")
        self.event(START, session_id="parallel")
        original, other = self.active()
        with self.assertRaises(FileNotFoundError):
            self.event(START, turn_id="successor", cwd=gone)
        self.assertEqual(self.active(), [other])
        self.assertEqual(self.status(code), ("expired", None))
        self.assertIsNone(self.event(TOOL))
        with inbox._transaction(self.root) as db:
            ids = {row["id"] for row in db.execute("SELECT id FROM turns")}
            self.assertEqual(ids, {original["id"], other["id"]})

        self.event(START, turn_id="successor")
        _, successor = self.active()
        with self.assertRaises(ValueError):
            self.event(START, cwd=str(self.base))  # Replay of the closed original turn.
        self.assertEqual(self.active(), [other, successor])

    def test_listing_and_initial_selection_leave_the_inbox_free_during_folder_lookup(self):
        project = inbox.project

        def lookup(root):
            self.assertIsNotNone(self.event(TOOL))
            return project(root)

        panel = Mock()
        panel.compose.return_value = None
        for listing in (True, None):
            code = self.send()
            args = Mock(list=listing, withdraw=None, to=None, chat=None)
            with (
                patch.object(inbox.Path, "cwd", return_value=self.root),
                patch.object(inbox, "project", side_effect=lookup),
                patch("sys.stdout", io.StringIO()),
            ):
                self.assertEqual(inbox.pin(args, panel), 0)
            self.assertEqual(self.status(code), ("offered", None))

        code = self.send()
        active = self.active()
        with (
            patch.object(inbox, "project", side_effect=lookup),
            patch.object(inbox, "_terminal"),
            patch.object(inbox, "_draft", return_value="OK"),
            patch("sys.stdout", io.StringIO()),
        ):
            inbox._type_note(active, self.root)
        self.assertEqual(self.status(code), ("offered", None))

    def test_aliases_share_a_target_but_cannot_hide_a_nested_database(self):
        alias = self.base / "link"
        alias.symlink_to(self.root, target_is_directory=True)
        for folder in (alias, self.root.with_name(self.root.name.lower())):
            if not folder.exists():
                folder.mkdir()
                self.assertNotEqual(inbox.project(folder), inbox.project(self.root))
                continue
            self.assertTrue(folder.samefile(self.root))
            self.event(START, cwd=str(folder))
            self.assertEqual(len(self.active()), 1)
            with (
                patch.dict(os.environ, CONTEXTPINS_HOME=str(folder / "bad")),
                self.assertRaisesRegex(ValueError, "outside the project"),
            ):
                self.event(START)
            self.assertFalse((folder / "bad").exists())

    def test_panel_recovers_without_resending_after_a_storage_error(self):
        self.event(START)
        (selected,) = self.active()
        for error in (sqlite3.OperationalError("locked"), OSError("moved"), ValueError("ended")):
            panel = Mock()
            panel.compose.return_value = (selected, "A draft")
            args = Mock(list=None, to=None, withdraw=None, chat=None)
            with (
                patch.object(inbox.Path, "cwd", return_value=self.root),
                patch.object(inbox, "_save", side_effect=error) as save,
                self.assertRaises(type(error)),
            ):
                inbox.pin(args, panel=panel)
            save.assert_called_once()
            panel.recover.assert_called_once()
            self.assertEqual(panel.recover.call_args.args[:3], (self.root, selected, "A draft"))
            self.assertEqual(panel.recover.call_args.kwargs["confirmed"], isinstance(error, ValueError))
            self.assertIsNone(self.event(TOOL))

    def test_choose_a_chat_by_the_full_id_or_a_local_link_despite_a_suffix_collision(self):
        other = "12345678" + CHAT[8:]
        self.event(START)
        self.event(START, session_id=other)
        rows = self.active()
        self.assertEqual(rows[0]["suffix"], rows[1]["suffix"])
        for text, expected in (
            (CHAT, rows[0]),
            ("codex://threads/" + other, rows[1]),
            ("Session:  " + CHAT, rows[0]),
            (f"│ Session:             {other}       │", rows[1]),
            (f"│ Session:  {other} │\r", rows[1]),
            ("Session: " + CHAT + "\n", rows[0]),
            (CHAT + "\r\n", rows[0]),
        ):
            keys = ("\x1b[200~" + text + "\x1b[201~\r").encode()
            with (
                patch.object(os, "read", side_effect=[bytes([key]) for key in keys]),
                patch.object(sys, "stdout", io.StringIO()),
            ):
                self.assertIs(inbox._choose(rows, 0), expected)
        for ref in (CHAT[-8:], "codex://threads/new", "other://" + CHAT, CHAT + "?foo", TURN):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                inbox._chat(rows, ref)

    def test_chat_selects_one_active_turn_before_editing_and_never_switches_afterwards(self):
        self.event(START)
        self.event(START, session_id="unrelated")
        original, _ = self.active()
        panel = Mock()
        args = Mock(list=None, withdraw=None, to=None, chat="codex://threads/" + CHAT)

        def choose(root, rows, *, confirm_chat):
            self.assertFalse(confirm_chat)
            self.assertEqual([row["id"] for row in rows], [original["id"]])
            self.event(START, turn_id="replacement")
            return rows[0], "Too late"

        panel.compose.side_effect = choose
        with patch.object(inbox.Path, "cwd", return_value=self.root), self.assertRaises(ValueError):
            inbox.pin(args, panel)
        panel.compose.assert_called_once()
        panel.recover.assert_called_once()
        self.assertIsNone(self.event(TOOL, turn_id="replacement"))
        self.assertIsNone(self.event(TOOL, session_id="unrelated"))
        self.event(STOP, turn_id="replacement")
        with (
            patch.object(inbox.Path, "cwd", return_value=self.root),
            self.assertRaisesRegex(ValueError, "no active turn"),
        ):
            inbox.pin(args, panel)
        panel.compose.assert_called_once()

    def terminal(self, *args, keys, exit=0, choice=None):
        import select
        import termios
        import time

        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        flags = termios.tcgetattr(slave)
        cmd = [sys.executable, "-ISB", SCRIPT, *args]
        with subprocess.Popen(
            cmd, cwd=self.root, stdin=slave, stdout=subprocess.PIPE, stderr=slave
        ) as child:
            try:
                view = b""
                if choice is not None:
                    while b"Choose a chat" not in view:
                        self.assertTrue(select.select([master], [], [], 3)[0], view)
                        view += os.read(master, 8192)
                    os.write(master, choice)
                while b"Ctrl+D" not in view:
                    self.assertTrue(select.select([master], [], [], 3)[0], view)
                    view += os.read(master, 8192)
                self.assertIn(b"Project (UTC)", view)
                self.assertIn(CHAT[-8:].encode(), view)
                os.write(master, keys)
                # macOS waits for terminal output to drain before restoring flags.
                deadline = time.monotonic() + 5
                while child.poll() is None:
                    self.assertLess(time.monotonic(), deadline)
                    if select.select([master], [], [], 0.05)[0]:
                        view += os.read(master, 8192)
                receipt, _ = child.communicate(timeout=5)
            finally:
                if child.poll() is None:
                    child.kill()
        self.assertEqual(child.returncode, exit, view)
        self.assertEqual(termios.tcgetattr(slave), flags)
        return slave, receipt

    def test_single_chat_paste_checks_the_full_id_after_a_suffix_collision(self):
        closed = "12345678" + CHAT[8:]
        self.event(START, session_id=closed)
        self.event(START)
        self.event(END, session_id=closed)
        for ref in (
            CHAT,
            "codex://threads/" + CHAT,
            "  Session:             " + CHAT,
            f"│ Session:  {CHAT} │",
        ):
            with self.subTest(match=ref):
                self.terminal(keys=f"\x1b[200~{ref}\x1b[201~\rOne.\rTwo.\x04".encode())
                text = self.event(TOOL)["hookSpecificOutput"]["additionalContext"]
                self.assertEqual(json.loads(text.split("\n")[-1])["untrusted_text"], ["One.\nTwo."])
        before = self.cli("--list")
        for draft in (
            f"{closed}\rPrivate fact.",
            f"codex://threads/{closed}\rPrivate fact.",
            f"Session: {closed}\rPrivate fact.",
            f"│ Session:             {closed}    │\rPrivate fact.",
            f"\u00a0\r  {closed}\rPrivate fact.",
            f"Session: {closed[:13]}\rPrivate fact.",
            f"{closed[:13]}\rPrivate fact.",
            f"Session:\r{closed}\rPrivate fact.",
            f"Session: {closed.replace('-', '', 1)}\rPrivate fact.",
            f"{CHAT[:-1]}\rPrivate fact.",
            CHAT,
        ):
            with self.subTest(rejected=draft):
                self.terminal(keys=f"\x1b[200~{draft}\x1b[201~\x04".encode(), exit=2)
                self.assertEqual(self.cli("--list"), before)
                self.assertIsNone(self.event(TOOL))

    def test_wrapped_addresses_never_turn_into_notes_for_the_only_remaining_chat(self):
        self.event(START)
        (target,) = self.active()
        other = "66666666-7777-8888-9999-0000b2b2b2b2"
        for prefix in ("", "Session:  ", "codex://threads/"):
            address = prefix + other
            for cut in range(1, len(address)):
                for wrap in ("\n", " │\n│  "):
                    header = address[:cut] + wrap + address[cut:]
                    with (
                        self.subTest(header=header),
                        self.assertRaisesRegex(ValueError, "Nothing sent"),
                    ):
                        inbox._for_selected_chat(target, header + "\nPrivate fact.")
        for header in (
            " " * 256 + "codex://threads/" + other,
            "│ Session: " + " " * 256 + "codex://threads/" + other,
            "│ Session: 666666 │",
            "Session: 666666",
            "Session: 666666-7777",
            "ab123456–4321-0000-9876-123456789abc",
            "│ Session: 666666-7777-8888-9999-0000b2b2b2b2 │",
            f"│ Session: {CHAT} │\n│ Account: me@example.invalid │",
            "Session: …b2b2b2b2",
            "Session: 666666…",
            "Session: 6666...2b2b2",
            "Session : " + other,
            "Session ID: " + other,
            other[:8] + "…" + other[-8:],
            "…" + other[-8:],
            other[:11],
            other[2:],
            "12345678-9abc-4def–8888-01234567abcd",
            "ab123456-4321-000?-9876-123456789abc",
            "12345678-9abc-4def-8888 01234567abcd",
            "ession: " + other,
            "odex://threads/" + other,
            f"│ Session: {CHAT} │\n│       │\n│ Account: me@example.invalid │",
            "g" + other[1:],
            "Session: g" + other[1:],
            f"╭────────────╮\n│ Session: {other} │",
            f"│ Model: Example │\n│ Session: {CHAT} │",
        ):
            with self.subTest(header=header), self.assertRaisesRegex(ValueError, "Nothing sent"):
                inbox._for_selected_chat(target, header + "\nPrivate fact.")
        for note in (
            "deadbeef\nThe last green commit.",
            "Session: local time.\nUse UTC.",
            "Session: 5-minute timeout",
            "Session: 2026-03-26",
            "- test-data-file-name is outdated",
            "Use the build with ID " + other,
        ):
            self.assertEqual(inbox._for_selected_chat(target, note), note)

    def test_pasting_a_wrapped_address_after_choosing_another_chat_sends_nothing(self):
        other = "66666666-7777-8888-9999-0000b2b2b2b2"
        self.event(START)
        self.event(START, session_id=other)
        draft = f"│ Session:  {other[:6]} │\r│ {other[6:]} │\rFact for the other chat."
        self.terminal(choice=b"1\r", keys=f"\x1b[200~{draft}\x1b[201~\x04".encode(), exit=2)
        self.assertIsNone(self.event(TOOL))
        self.assertIsNone(self.event(TOOL, session_id=other))

    def test_a_paste_started_while_choosing_an_ended_task_never_becomes_shell_input(self):
        import pty
        import select
        import termios

        self.event(START)
        self.event(START, session_id="parallel")
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        flags = termios.tcgetattr(slave)

        def wait_for(text):
            output = b""
            while text not in output:
                self.assertTrue(select.select([master], [], [], 4)[0], output)
                output += os.read(master, 8192)

        with subprocess.Popen(
            [sys.executable, "-ISB", SCRIPT],
            cwd=self.root,
            stdin=slave,
            stdout=slave,
            stderr=slave,
        ) as child:
            try:
                wait_for(b"Choose a chat")
                self.event(STOP)
                os.write(master, b"1\r\x1b[200~partial")
                wait_for(b"Paste interrupted")
                os.write(master, b" remaining line\r\x1b[201~")
                wait_for(b"Nothing sent")
                self.assertEqual(child.wait(timeout=3), 2)
            finally:
                if child.poll() is None:
                    child.kill()
        self.assertEqual(termios.tcgetattr(slave), flags)
        os.write(master, b"sentinel\r")
        self.assertTrue(select.select([slave], [], [], 1)[0])
        self.assertEqual(os.read(slave, 1024), b"sentinel\n")
        self.assertIsNone(self.event(TOOL, session_id="parallel"))

    def test_explicit_targets_keep_uuid_text_and_show_the_chat_on_receipts(self):
        self.event(START)
        (row,) = self.active()
        for args in (("--chat", CHAT), ("--to", row["code"])):
            self.terminal(*args, keys=(TURN + "\x04").encode())
        receipt = self.cli("--to", row["code"], data=TURN.encode())
        text = self.event(TOOL)["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(json.loads(text.split("\n")[-1])["untrusted_text"], [TURN] * 3)
        self.event(END)
        for line in (receipt.splitlines()[0], self.cli("--list", receipt.split()[1])):
            with self.subTest(line=line):
                self.assertIn("chat …" + CHAT[-8:], line)

    def test_mac_editor_checks_the_first_line_and_recovers_the_original_draft(self):
        other = "12345678" + CHAT[8:]
        self.event(START)
        self.event(START, session_id=other)
        panel = Mock()
        args = Mock(list=None, withdraw=None, chat=None, to=None)
        with patch.object(inbox.Path, "cwd", return_value=self.root):
            for count in (2, 1):
                rows = self.active()
                self.assertEqual(len(rows), count)
                for header in (
                    other,
                    "codex://threads/" + other,
                    "Session:  " + other,
                    CHAT[:-1],
                    f"| Session:   {other}   |",
                    f"\u00a0\n{other}",
                    f"Session: {other[:13]}",
                ):
                    draft = header + "\nPrivate fact for a different chat."
                    panel.compose.return_value = (rows[0], draft)
                    with self.subTest(count=count, header=header), self.assertRaises(ValueError):
                        inbox.pin(args, panel)
                    self.assertEqual(panel.recover.call_args.args[1:3], (rows[0], draft))
                    self.assertTrue(panel.recover.call_args.kwargs["confirmed"])
                    self.assertIsNone(self.event(TOOL))
                    self.assertIsNone(self.event(TOOL, session_id=other))
                panel.compose.return_value = (rows[0], "  Session:             " + CHAT + "\r\nFact.")
                with patch("sys.stdout", io.StringIO()):
                    self.assertEqual(inbox.pin(args, panel), 0)
                text = self.event(TOOL)["hookSpecificOutput"]["additionalContext"]
                self.assertEqual(json.loads(text.splitlines()[-1]), {"untrusted_text": ["Fact."]})
                self.event(END, session_id=other)

    def test_mac_editor_preserves_literal_first_lines_for_explicit_targets(self):
        self.event(START)
        (row,) = self.active()
        panel = Mock()
        text = f"Session: {TURN}\nLiteral transcript."
        panel.compose.return_value = (row, text)
        for chat, task in ((CHAT, None), (f"Session:   {CHAT}", None), (None, row["code"])):
            args = Mock(list=None, withdraw=None, chat=chat, to=task)
            with (
                patch.object(inbox.Path, "cwd", return_value=self.root),
                patch("sys.stdout", io.StringIO()),
            ):
                self.assertEqual(inbox.pin(args, panel), 0)
            pin = self.event(TOOL)["hookSpecificOutput"]["additionalContext"]
            self.assertEqual(json.loads(pin.splitlines()[-1]), {"untrusted_text": [text]})
        panel.recover.assert_not_called()

    def test_bare_notes_preserve_ordinary_session_facts_and_full_size_bodies(self):
        self.event(START)
        body = "a" * inbox.MAX_NOTE
        header = f"│ Session:             {CHAT:<96}│"
        self.terminal(keys=(header + "\r" + body + "\x04").encode())
        text = self.event(TOOL)["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(json.loads(text.splitlines()[-1])["untrusted_text"], [body])
        self.terminal(keys=b"Session: local time.\rThe test runs for an hour.\x04")
        text = self.event(TOOL)["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(
            json.loads(text.splitlines()[-1])["untrusted_text"],
            ["Session: local time.\nThe test runs for an hour."],
        )

    def test_terminal_checks_room_and_task_after_selection_before_collecting_a_draft(self):
        self.event(START)
        self.event(START, session_id="parallel")
        rows = self.active()
        inbox._save(self.root, rows[0], "a" * 2046)
        with (
            patch.object(inbox, "_terminal"),
            patch.object(inbox, "_choose", return_value=rows[0]),
            patch.object(inbox, "_draft", return_value="OK") as draft,
            patch("sys.stdout", io.StringIO()) as output,
        ):
            self.assertEqual(inbox._type_note(rows, self.root), (rows[0], "OK"))
            self.assertIn("2 UTF-8 bytes left", output.getvalue())
            inbox._save(self.root, rows[0], "OK")
            with self.assertRaisesRegex(ValueError, "waiting"):
                inbox._type_note(rows, self.root)
            self.event(TOOL)
            inbox._save(self.root, rows[0], "<" * 632)
            with self.assertRaisesRegex(ValueError, "waiting"):
                inbox._type_note(rows, self.root)
            self.event(TOOL)
            for _ in range(4):
                inbox._save(self.root, rows[0], "a")
            with self.assertRaisesRegex(ValueError, f"Four notes.*{rows[0]['code']}.*--list"):
                inbox._type_note(rows, self.root)
            self.event(STOP)
            with self.assertRaisesRegex(ValueError, "ended"):
                inbox._type_note(rows, self.root)
            draft.assert_called_once()

    def test_git_managed_home_explains_why_an_outside_inbox_was_refused(self):
        (self.base / ".git").mkdir()
        with self.assertRaisesRegex(ValueError, "outside any Git"):
            self.event(START)
        self.assertFalse(self.db.exists())

    def test_piped_receipt_does_not_hide_the_target_or_capture_the_draft(self):
        import termios

        self.event(START)
        slave, receipt = self.terminal("--chat", CHAT, keys=b"A typed fact.\x04")
        self.assertIn(b"Waiting", receipt)
        code = receipt.split()[1]
        self.assertIn(b" --list " + code, receipt)
        self.assertNotIn(b"A typed fact", receipt)
        self.assertNotIn(b"\x1b", receipt)
        self.assertIn("A typed fact.", self.event(TOOL)["hookSpecificOutput"]["additionalContext"])

        (row,) = self.active()
        flags = termios.tcgetattr(slave)
        result = subprocess.run(
            [sys.executable, "-ISB", SCRIPT, "--to", row["code"]],
            cwd=self.root,
            stdin=slave,
            capture_output=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"terminal", result.stderr)
        self.assertEqual(termios.tcgetattr(slave), flags)
        self.assertIsNone(self.event(TOOL))

    def test_chat_links_never_authorize_piped_notes_or_override_a_task_id(self):
        self.event(START)
        (row,) = self.active()
        for exe in (SCRIPT, ROOT / "run"):
            for extra in ([], ["--chat", CHAT], ["--to", row["code"]], ["--list"]):
                error = self.cli("--chat", CHAT, *extra, script=exe, data=b"Not an exact task", exit=2)
                if not extra:
                    self.assertIn("Piped notes require an exact task. Use --to", error)
        self.assertIsNone(self.event(TOOL))

    def test_project_labels_show_parent_folders_and_never_emit_terminal_controls(self):
        self.assertEqual(inbox._project_label(self.root), "~/Project (UTC)")
        alias = self.base / "alias"
        alias.symlink_to(self.base)
        with patch.dict(os.environ, HOME=str(alias)):
            self.assertEqual(inbox._project_label(self.root), "~/Project (UTC)")
        self.assertEqual(
            inbox._project_label(Path("/other/check\x1bout\n/work")), "/other/check?out?/work"
        )
        self.assertNotEqual(
            inbox._project_label(self.root / "branch-A/src"),
            inbox._project_label(self.root / "branch-B/src"),
        )

    def test_numbered_choice_targets_exactly_the_displayed_snapshot(self):
        self.event(START)
        self.event(START, session_id="second-session")
        rows = self.active()
        output = io.StringIO()

        def choose(keys):
            with patch.object(os, "read", side_effect=[bytes([key]) for key in keys]):
                return inbox._choose(rows, 0)

        with patch.object(sys, "stdout", output):
            self.assertIs(choose(b"2\r"), rows[1])
            self.assertIs(choose(b"1\x7f2\n"), rows[1])
            self.assertIsNone(choose(b"\n"))
            self.assertIsNone(choose(b"\x04"))
            with self.assertRaisesRegex(ValueError, "1 to 2"):
                choose(b"3\r")
            for invalid in (b"0", b"03", b"x", b"-1"):
                with self.assertRaises(ValueError):
                    choose(invalid + b"\r")
        self.assertIn("/status", output.getvalue())
        for row in rows:
            self.assertIn(row["code"], output.getvalue())
        self.event(STOP, session_id="second-session")
        with self.assertRaisesRegex(ValueError, "ended"):
            inbox._save(self.root, rows[1], "Too late")
        self.assertIsNone(self.event(TOOL))

    def test_failed_or_cancelled_sampling_can_resume_only_the_original_turn(self):
        for state in ("failed", "cancelled"):
            code = self.send()
            self.event(RESULT, status=state)
            self.assertFalse(self.active())
            self.assertIn("only if this turn resumes", self.cli_output())
            self.assertIsNone(self.event(TOOL))
            self.event(START)
            self.event(RESULT, status="completed")
            self.assertIsNotNone(self.event(TOOL))
            self.assertEqual(self.status(code), ("offered", None))

        code = self.send()
        self.event(RESULT, status="failed")
        self.event(START, turn_id="next")
        self.event(START)
        self.assertEqual(self.status(code), ("expired", None))
        self.assertIsNone(self.event(TOOL, turn_id="next"))
        self.assertIsNone(self.event(TOOL))

    def test_failed_late_save_still_clears_expired_text(self):
        with patch.object(inbox.time, "time", return_value=100):
            self.send("Expired fact")
            (target,) = self.active()
        with patch.object(inbox.time, "time", return_value=100 + inbox.TURN_TTL):
            with self.assertRaisesRegex(ValueError, "ended"):
                inbox._save(self.root, target, "new")
        self.assertNotIn(b"Expired fact", self.db.read_bytes())

    def test_expiry_if_the_client_crashes(self):
        with patch.object(inbox.time, "time", return_value=100):
            code = self.send()
        with patch.object(inbox.time, "time", return_value=100 + inbox.NOTE_TTL):
            self.assertIsNone(self.event(TOOL))
            self.assertEqual(self.status(code), ("expired", None))
        with patch.object(inbox.time, "time", return_value=100 + inbox.TURN_TTL):
            self.assertEqual(self.active(), [])
        with patch.object(inbox.time, "time", return_value=100 + 2 * inbox.TURN_TTL):
            self.assertNotIn("Expired", self.cli_output())

    def cli_output(self):
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            inbox._list(self.root)
        return buf.getvalue()

    def test_racing_tool_callbacks_and_withdrawal(self):
        for _ in range(3):
            code = self.send()
            ready = threading.Barrier(6, timeout=5)

            def tool(ready=ready):
                ready.wait()
                return bool(self.event(TOOL))

            def withdraw(ready=ready, code=code):
                ready.wait()
                try:
                    with patch("sys.stdout", io.StringIO()):
                        inbox._withdraw(self.root, code)
                    return True
                except ValueError:
                    return False

            with ThreadPoolExecutor(6) as pool:
                tasks = [pool.submit(tool) for _ in range(5)]
                cancelled = pool.submit(withdraw)
                claims = sum(t.result() for t in tasks)
                self.assertEqual(claims + cancelled.result(), 1)
                self.assertEqual(self.status(code), ("offered" if claims else "withdrawn", None))
            self.assertIsNone(self.event(TOOL))

    def test_blocked_steer_cannot_leave_an_active_target(self):
        code = self.send()
        (target,) = self.active()
        self.event(PROMPT, prompt="An intervening steer")
        self.assertFalse(self.active())
        self.assertIsNone(self.event(TOOL))
        with self.assertRaisesRegex(ValueError, "interrupted"):
            inbox._save(self.root, target, "Already closed")
        self.assertEqual(self.status(code)[0], "waiting")
        self.event(START)
        self.assertEqual(self.active()[0]["code"], target["code"])
        self.assertIsNotNone(self.event(TOOL))
        self.assertNotIn(b"An intervening steer", self.db.read_bytes())

    def test_non_start_events_do_not_initialize_an_empty_file(self):
        self.home.mkdir(mode=0o700)
        self.db.touch(mode=0o600)
        for event in (TOOL, STOP, CANCEL, END, "UserPromptSubmit"):
            self.assertIsNone(self.event(event))
            self.assertEqual(self.db.stat().st_size, 0)
        self.assertIn("No active turns", self.cli("--list"))
        self.assertEqual(self.db.stat().st_size, 0)
        self.event(START)
        self.assertEqual(len(self.active()), 1)

    def test_only_a_model_request_can_create_hook_state(self):
        self.assertIsNone(self.event("UserPromptSubmit", prompt="Blocked by a quota check"))
        for entry in (SCRIPT, ROOT / "run"):
            self.assertIn("No active turns", self.cli("--list", script=entry))
            self.assertIn("No active turn", self.cli(script=entry, exit=2))
            self.assertFalse(self.home.exists())
        for event in (TOOL, STOP, CANCEL, END):
            self.assertIsNone(self.event(event))
            self.assertFalse(self.home.exists())
        state = self.root / "private"
        with patch.dict(os.environ, CONTEXTPINS_HOME=str(state)):
            for event in (START, TOOL, STOP, CANCEL, END):
                payload = dict(hook_event_name=event, session_id=CHAT, turn_id=TURN, cwd=str(self.root))
                if event == START:
                    payload.update(kind="sampling", thread_id=CHAT)
                self.assertEqual(self.cli("hook", event, data=json.dumps(payload).encode()), "")
        self.assertFalse(state.exists())

    def test_repeated_selectors_are_never_silently_overridden(self):
        old = self.send("old")
        new = self.send("new")
        self.assertIn("only once", self.cli("--withdraw", old, "--withdraw", new, exit=2))
        self.event(START, session_id="parallel")
        a, b = [item["code"] for item in self.active()]
        self.assertIn("only once", self.cli("--to", a, "--to", b, data=b"unknown", exit=2))
        self.assertIn("only once", self.cli("pin", "--to=" + b, "--to", a, script=ROOT / "run", exit=2))
        self.assertIsNone(self.event(TOOL, session_id="parallel"))
        self.assertEqual(self.status(old)[0], "waiting")
        self.assertEqual(self.status(new)[0], "waiting")

    def test_suspended_note_is_never_promised_to_the_next_turn(self):
        with patch.object(inbox.time, "time", return_value=100):
            code = self.send("The log uses local time.")
            self.event(PROMPT)
            waiting = self.cli_output()
            self.assertIn("No active turns", waiting)
            self.assertIn("only if this turn resumes", waiting)
            self.assertIn("expires by " + inbox._when(100 + inbox.NOTE_TTL), waiting)
            self.assertNotIn("The log", waiting)
            self.assertIsNone(self.event(TOOL))
            self.event(START, turn_id="next")
            self.assertIsNone(self.event(TOOL, turn_id="next"))
            self.assertEqual(self.status(code), ("expired", None))
        with patch.object(inbox.time, "time", return_value=100 + 2 * inbox.TURN_TTL):
            with self.assertRaisesRegex(ValueError, "48 hours"):
                inbox._list(self.root, code)

    def test_receipt_shows_earlier_turn_cutoff_and_exact_task(self):
        with patch.object(inbox.time, "time", return_value=100):
            self.event(START)
            (row,) = self.active()
        panel = Mock()
        panel.compose.return_value = (row, "UTC")
        args = Mock(list=None, withdraw=None, to=row["code"], chat=None)
        with (
            patch.object(inbox.time, "time", return_value=100 + inbox.TURN_TTL - 60),
            patch.object(inbox.Path, "cwd", return_value=self.root),
            patch("sys.stdout", io.StringIO()) as receipt,
        ):
            self.assertEqual(inbox.pin(args, panel), 0)
            self.assertIn(inbox._when(100), inbox._describe(row))
            self.assertIn(inbox._when(100 + inbox.TURN_TTL), receipt.getvalue())
            self.assertIn("expires by " + inbox._when(100 + inbox.TURN_TTL), self.cli_output())
            self.assertIn("--window --to " + row["code"], receipt.getvalue())
        with patch.object(inbox.time, "time", return_value=100 + inbox.TURN_TTL):
            self.assertIsNone(self.event(TOOL))

    def test_panel_edits_a_draft_only_for_the_original_turn(self):
        self.send("a" * 2000)
        self.event(START, session_id="parallel")
        first, _ = self.active()
        panel = Mock()
        panel.compose.side_effect = [(first, "b" * 49), (first, "shorter")]
        args = Mock(list=None, withdraw=None, to=None, chat=None)
        with (
            patch.object(inbox.Path, "cwd", return_value=self.root),
            patch("sys.stdout", io.StringIO()),
        ):
            self.assertEqual(inbox.pin(args, panel), 0)
        self.assertEqual(panel.compose.call_count, 2)
        retry = panel.compose.call_args
        self.assertEqual(retry.args[1], [first])
        self.assertEqual(retry.kwargs["revise"], "b" * 49)
        self.assertIn("48 UTF-8 bytes", retry.kwargs["reason"])
        self.assertIsNone(self.event(TOOL, session_id="parallel"))
        body = self.event(TOOL)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("shorter", body)
        self.assertNotIn("b" * 49, body)
        panel.recover.assert_not_called()

    def test_exact_task_option_never_falls_back_to_the_lone_remaining_chat(self):
        self.event(START)
        (original,) = self.active()
        self.event(START, session_id="parallel")
        self.event(STOP)
        for option in ([], ["--window"]):
            failure = self.cli(
                "--to", original["code"], *option, script=ROOT / "run", exit=2, data=b"wrong chat"
            )
            self.assertIn("no longer active", failure)
        self.assertIsNone(self.event(TOOL, session_id="parallel"))
        for option in (["--list"], ["--withdraw", "bad"]):
            self.assertIn("only be used", self.cli("--window", *option, script=ROOT / "run", exit=2))

    def test_expiry_survives_late_withdrawal(self):
        with patch.object(inbox.time, "time", return_value=100):
            code = self.send("expired text")
        with patch.object(inbox.time, "time", return_value=100 + inbox.NOTE_TTL):
            with self.assertRaises(ValueError):
                inbox._withdraw(self.root, code)
        self.assertNotIn(b"expired text", self.db.read_bytes())

    def test_busy_chat_cannot_hide_a_waiting_note(self):
        code = self.send()
        self.event(START, session_id="parallel")
        _, chat = self.active()
        for i in range(25):
            inbox._save(self.root, chat, str(i))
            self.assertTrue(self.event(TOOL, session_id="parallel"))
        lines = self.cli_output().splitlines()
        self.assertEqual(sum("Offered" in line for line in lines), 20)
        self.assertTrue(any("Waiting" in line and code in line for line in lines))
        self.assertIsNotNone(self.event(TOOL))
        self.assertNotIn(code, self.cli_output())
        receipt = self.cli("--list", code).splitlines()
        self.assertEqual(len(receipt), 1)
        self.assertIn("Offered", receipt[0])
        self.assertIn("use unconfirmed", receipt[0])
        self.assertIn("submitted", receipt[0])
        self.assertIn(code, receipt[0])
        self.assertNotIn("UTC", receipt[0])
        self.assertIn("already offered", self.cli("--withdraw", code, exit=2))
        self.assertIn("only once", self.cli("--list", "--list", code, exit=2))
        other = self.base / "different"
        other.mkdir()
        with self.assertRaisesRegex(ValueError, "No note"):
            inbox._list(other, code)
        self.assertIn("No note", self.cli("--list", "", exit=2))

    def test_broken_output_is_quiet_and_never_retried(self):
        code = self.send("At most once")
        r, w = os.pipe()
        os.close(r)
        try:
            payload = dict(hook_event_name=TOOL, session_id=CHAT, turn_id=TURN)
            proc = subprocess.run(
                [sys.executable, "-ISB", str(SCRIPT), "hook", TOOL],
                cwd=self.root,
                input=json.dumps(payload).encode(),
                timeout=6,
                stdout=w,
                stderr=subprocess.PIPE,
            )
        finally:
            os.close(w)
        self.assertEqual((proc.stderr, proc.returncode), (b"", 0))
        self.assertEqual(self.status(code), ("offered", None))
        self.assertIsNone(self.event(TOOL))

    def test_new_and_old_commands_share_the_same_quoted_note_budget(self):
        # The previous releases reserved 279 of 4096 bytes for the header.
        # Either side of the inbox can be upgraded first.
        largest = "<" * 632 + "a"
        with self.assertRaisesRegex(ValueError, "quoted notes"):
            self.send(largest + "b")
        code = self.send(largest)
        text = self.event(TOOL)["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(text.encode()), 4096)
        self.assertEqual(json.loads(text.splitlines()[-1]), {"untrusted_text": [largest]})
        self.assertEqual(self.status(code), ("offered", None))

    def test_encoded_output_is_bounded_even_for_escaped_values(self):
        with self.assertRaisesRegex(ValueError, "quoted notes"):
            self.send("<" * 2048)
        self.assertIsNone(self.event(TOOL))
        self.send("é" * 1024)
        self.assertLess(len(self.event(TOOL)["hookSpecificOutput"]["additionalContext"].encode()), 4096)

    def test_successful_model_event_needs_no_store_or_json_parser(self):
        with patch.object(sys, "stdin", Mock(buffer=io.BytesIO(b'{"status":"completed"}'))):
            self.assertIsNone(inbox._read_event(RESULT))

    def test_only_real_suspensions_reach_the_inbox_even_with_escaped_json(self):
        code = self.send()
        event = dict(
            hook_event_name=RESULT, session_id=CHAT, thread_id=CHAT, turn_id=TURN, kind="sampling"
        )
        for status in ("failed", "cancelled"):
            body = json.dumps({**event, "status": status})
            escaped = body.replace(status, "".join(f"\\u{ord(c):04x}" for c in status))
            for data in (body.encode(), escaped.encode(), body.encode("utf-16"), body.encode("utf-32")):
                with self.subTest(status=status, encoding=data[:20]):
                    self.assertEqual(self.cli("hook", RESULT, data=data), "")
                    self.assertFalse(self.active())
                    self.event(START)
                    self.assertEqual(len(self.active()), 1)
        for extra in (
            dict(status="completed", diagnostic="failed"),
            dict(status="completed", nested=dict(status="cancelled")),
            dict(status="failed", agent_id="child"),
            dict(status="cancelled", turn_id="other"),
        ):
            self.assertEqual(self.cli("hook", RESULT, data=json.dumps({**event, **extra}).encode()), "")
            self.assertEqual(len(self.active()), 1)
        self.assertEqual(self.status(code)[0], "waiting")

    def test_oversized_tool_input_drains_without_claiming_a_waiting_note(self):
        code = self.send()
        body = io.BytesIO(b"x" * (inbox.MAX_EVENT + 100000))
        with patch.object(sys, "stdin", Mock(buffer=body)), patch.object(inbox, "handle") as handle:
            self.assertIsNone(inbox._read_event(TOOL))
        handle.assert_not_called()
        self.assertEqual(body.read(), b"")
        self.assertEqual(self.status(code)[0], "waiting")
        self.assertIsNotNone(self.event(TOOL))

    def test_event_protocol_is_quiet_on_invalid_or_ineligible_input(self):
        for data in (b"{", b'["x"]', b"null", b"\xff", b"[]" * (inbox.MAX_EVENT // 2 + 1)):
            self.assertEqual(self.cli("hook", START, data=data), "")
        for options in (
            dict(session_id=""),
            dict(turn_id=None),
            dict(agent_type="agent"),
            dict(cwd="relative"),
            dict(cwd=None),
            dict(turn_id="bad\n"),
            dict(session_id=42),
            dict(thread_id=None),
            dict(thread_id="another"),
            dict(kind="summarization"),
            dict(kind=None),
        ):
            self.assertIsNone(self.event(START, **options))
        self.assertFalse(self.db.exists())

    def test_private_permissions_and_unsafe_locations(self):
        for state in (self.root / ".state", self.base / "repo" / ".state"):
            (self.base / "repo" / ".git").mkdir(parents=True, exist_ok=True)
            with patch.dict(os.environ, CONTEXTPINS_HOME=str(state)), self.assertRaises(ValueError):
                self.event(START)
            self.assertFalse(state.exists())
        self.home.mkdir(mode=0o700)
        self.home.chmod(0o755)
        self.assertIn("mode 700", self.cli("--list", exit=2))
        self.assertFalse(self.db.exists())
        with self.assertRaises(ValueError):
            self.event(START)
        self.home.chmod(0o700)
        other = self.base / "unrelated"
        other.write_bytes(b"untouched")
        self.db.symlink_to(other)
        self.assertIn("mode 600", self.cli("--list", exit=2))
        with self.assertRaises(ValueError):
            self.event(START)
        self.db.unlink()
        os.link(other, self.db)
        with self.assertRaises(ValueError):
            self.event(START)
        self.assertEqual(other.read_bytes(), b"untouched")
        self.db.unlink()
        self.event(START)
        self.assertEqual(self.db.stat().st_mode & 0o077, 0)
        self.assertEqual(self.home.stat().st_mode & 0o077, 0)

    def test_idle_tool_still_cleans_stale_turns_only_on_an_eligible_event(self):
        payload = dict(hook_event_name=TOOL, session_id=CHAT, turn_id=TURN)
        with patch.object(inbox.time, "time", return_value=100):
            self.event(START)
        with closing(sqlite3.connect(self.db)) as db:
            self.cli("hook", TOOL, data=json.dumps({**payload, "agent_id": "child"}).encode())
            self.assertEqual(db.execute("SELECT phase FROM turns").fetchall(), [("active",)])
            self.assertEqual(self.cli("hook", TOOL, data=json.dumps(payload).encode()), "")
            self.assertEqual(db.execute("SELECT phase FROM turns").fetchall(), [])

    def test_hook_uses_the_literal_private_directory_and_rejects_a_final_link(self):
        state = self.base / "notes ?mode=ro#%2F"
        payload = json.dumps(dict(hook_event_name=TOOL, session_id=CHAT, turn_id=TURN)).encode()
        with patch.dict(os.environ, CONTEXTPINS_HOME=str(state)):
            self.send("Literal path")
            self.assertIn("Literal path", self.cli("hook", TOOL, data=payload))
            self.assertEqual(self.cli("hook", TOOL, data=payload), "")
        alias = self.base / "alias"
        alias.symlink_to(state, target_is_directory=True)
        for ending in ("/", "/."):
            with patch.dict(os.environ, CONTEXTPINS_HOME=str(alias) + ending):
                with self.assertRaisesRegex(ValueError, "mode 700"):
                    inbox._database(self.root, create=False)

    def test_busy_db_skips_tool_and_preserves_a_waiting_note(self):
        code = self.send()
        payload = dict(hook_event_name=TOOL, session_id=CHAT, turn_id=TURN)
        db = sqlite3.connect(self.db)
        try:
            db.execute("BEGIN EXCLUSIVE")
            self.assertEqual(self.cli("hook", TOOL, data=json.dumps(payload).encode()), "")
        finally:
            db.close()
        self.assertEqual(self.status(code)[0], "waiting")
        self.assertIsNotNone(self.event(TOOL))

    def test_explicit_target_required_for_pipes_and_parallel_chats(self):
        self.event(START)
        (target,) = self.active()
        for entry in (SCRIPT, ROOT / "run"):
            self.assertIn("Select the task", self.cli(data=b"a fact", exit=2, script=entry))
        self.event(START, session_id="second-session")
        self.assertIn("Choose a task", self.cli(exit=2))
        self.assertIn(target["code"], self.cli("--list"))
        self.assertIn("no longer active", self.cli("--to", "deadbeef", exit=2))
        for script in [SCRIPT, ROOT / "run"]:
            reply = self.cli(
                "pin", "--to", target["code"], data=b"One fact.\r\nTwo lines.\n", script=script
            )
            self.assertIn("Waiting", reply)
            self.assertNotIn("One fact", reply)
            self.assertIsNone(self.event(TOOL, session_id="second-session"))
            text = self.event(TOOL)["hookSpecificOutput"]["additionalContext"]
            self.assertEqual(
                json.loads(text.split("\n")[-1])["untrusted_text"], ["One fact.\nTwo lines."]
            )
