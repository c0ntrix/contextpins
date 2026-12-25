import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from contextpins.evidence import make_pin
from contextpins.notes import Book, compose, deliver, normalize, report
from contextpins.transport import Client, Refused, Target, Unavailable, _identity, _root_thread


class Fake:
    def __init__(self, target, issue=None):
        self.current = target
        self.issue = issue
        self.writes = []

    def __call__(self, socket):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def target(self, root, thread):
        return self.current

    def steer(self, selected, uid, text):
        self.writes.append((selected.turn, uid, text))
        if self.issue:
            raise self.issue


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.state = self.root / "private"
        self.book = Book(self.state)
        self.addCleanup(self.book.__exit__)
        self.target = Target(
            str(self.root),
            _identity(self.root),
            "socket",
            "server",
            str(uuid4()),
            str(uuid4()),
            12,
            "PRIVATE TITLE",
        )
        self.pin = make_pin(self.root, None, [])
        self.foo = self.draft("Compatibility")
        self.entry = "/tmp/local app/run"

    def draft(self, text):
        return self.book.create(self.root, self.target, text, self.pin)[0]

    def test_one_click_and_duplicate(self):
        same, new = self.book.create(self.root, self.target, "Compatibility ", self.pin)
        self.assertFalse(new)
        agent = Fake(self.target)
        for row in (self.foo, same):
            self.assertEqual(deliver(self.book, row, self.entry, agent)["state"], "accepted")
        self.assertEqual(len(agent.writes), 1)
        self.assertNotIn("PRIVATE TITLE", (self.state / "notes.sqlite3").read_bytes().decode("latin1"))
        self.assertEqual(report(self.book.items(self.root)[0])["check"]["state"], "open")
        self.assertIn(f"'{Path(self.entry).resolve()}'", agent.writes[0][2])

    def test_eight_concurrent_senders(self):
        barrier = threading.Barrier(8)
        agent = Fake(self.target)

        def run(_):
            with Book(self.state) as book:
                row, _ = book.create(self.root, self.target, "Compatibility", self.pin)
                barrier.wait(timeout=5)
                return deliver(book, row, self.entry, agent)["state"]

        with ThreadPoolExecutor(8) as pool:
            states = list(pool.map(run, range(8)))
        self.assertIn("accepted", states)
        self.assertEqual(len(agent.writes), 1)

    def test_connection_lost_after_acceptance(self):
        for error, expected in [
            (Unavailable(), "unknown"),
            (TimeoutError(), "unknown"),
            (Refused(-32600), "rejected"),
            (Refused(-32603), "unknown"),
        ]:
            row = self.draft(str(uuid4()))
            agent = Fake(self.target, error)
            result = deliver(self.book, row, self.entry, agent)
            self.assertEqual(result["state"], expected)
            with Book(self.state) as restart:
                deliver(restart, row, self.entry, agent)
                deliver(restart, result, self.entry, agent)
            self.assertEqual(len(agent.writes), 1)

    def test_process_crash_and_restart(self):
        agent = Fake(self.target, KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            deliver(self.book, self.foo, self.entry, agent)
        with Book(self.state) as restart:
            row = restart.items(self.root)[0]
            self.assertEqual(row["state"], "unknown")
            result = deliver(restart, row, self.entry, agent)
            self.assertEqual(result["state"], "unknown")
        self.assertEqual(len(agent.writes), 1)

    def test_paused_or_ended_and_switched_targets(self):
        for active in (
            None,
            replace(self.target, turn=str(uuid4())),
            replace(self.target, thread=str(uuid4())),
            replace(self.target, instance="restart"),
            replace(self.target, folder_id="moved"),
        ):
            row = self.draft(str(uuid4()))
            agent = Fake(active)
            result = deliver(self.book, row, self.entry, agent)
            self.assertEqual(result["state"], "closed")
            agent.current = self.target
            deliver(self.book, row, self.entry, agent)
            self.assertEqual(agent.writes, [])

    def test_disconnect_before_sending_can_be_withdrawn(self):
        with patch.object(Fake, "target", side_effect=Unavailable()), self.assertRaises(Unavailable):
            deliver(self.book, self.foo, self.entry, Fake(self.target))
        self.assertEqual(self.book.items(self.root)[0]["state"], "draft")
        self.book.discard(self.foo)
        self.assertFalse(self.book.items(self.root))
        fake = Fake(self.target)
        with self.assertRaises(ValueError):
            deliver(self.book, self.foo, self.entry, fake)
        self.assertFalse(fake.writes)

    def test_manual_and_multiple_notes(self):
        manual, _ = self.book.create(self.root, None, "A", self.pin)
        agent = Fake(self.target)
        self.assertEqual(deliver(self.book, manual, self.entry, agent)["state"], "manual")
        self.assertEqual(len(agent.writes), 0)
        for row in (self.foo, self.draft("Extra condition")):
            done = deliver(self.book, row, self.entry, agent)
            with self.assertRaises(ValueError):
                self.book.discard(done)
        self.assertEqual(len(agent.writes), 2)
        self.assertNotEqual(agent.writes[0][1], agent.writes[1][1])
        self.assertEqual(len(self.book.items(self.root)), 3)

    def test_note_is_text_not_shell(self):
        for text in ("", "   ", "a\nb", "a\x1b[31m", "\u202etext", "x" * 4097):
            with self.assertRaises(ValueError):
                normalize(text)
        row = self.draft("Keep $HOME; $(touch NEVER) ' passed verbatim")
        self.assertEqual(compose(row, self.entry).splitlines()[1], row["text"])
        self.assertFalse((self.root / "NEVER").exists())

    def test_private_storage(self):
        self.assertEqual(os.stat(self.state).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(self.state / "notes.sqlite3").st_mode & 0o777, 0o600)
        bad = self.root / "other"
        bad.mkdir(mode=0o700)
        (bad / "notes.sqlite3").symlink_to(self.state / "notes.sqlite3")
        with self.assertRaises(ValueError):
            Book(bad)


class Protocol(unittest.TestCase):
    def test_only_user_steer_and_confirmed_target(self):
        client = Client("/tmp/example")
        client.instance = "1"
        t = Target("/project", "id", client.path, "1", str(uuid4()), str(uuid4()), 12)
        uid = str(uuid4())
        with patch.object(client, "_rpc", return_value={"turnId": "other"}) as rpc:
            with self.assertRaises(Unavailable):
                client.steer(t, uid, "hello")
            rpc.assert_called_once_with(
                "turn/steer",
                {
                    "threadId": t.thread,
                    "expectedTurnId": t.turn,
                    "clientUserMessageId": uid,
                    "input": [{"type": "text", "text": "hello", "text_elements": []}],
                },
            )
        for method in (
            "turn/start",
            "turn/interrupt",
            "thread/resume",
            "thread/inject_items",
            "thread/items/list",
        ):
            with self.assertRaises(ValueError):
                client.read(method)

    def test_subagent_and_blocked_turns_are_ineligible(self):
        t = dict(
            id=str(uuid4()),
            cwd="/root",
            parentThreadId=None,
            attachedToThreadId=None,
            agentRole=None,
            agentNickname=None,
            source="cli",
            ephemeral=False,
            canAcceptDirectInput=True,
            status=dict(type="active", activeFlags=[]),
            environments=[dict(environmentId="local", cwd="/root")],
        )
        self.assertTrue(_root_thread(t, "/root"))
        for changes in (
            dict(parentThreadId="p"),
            dict(attachedToThreadId="p"),
            dict(agentNickname="sub"),
            dict(agentRole="worker"),
            dict(source={"subAgent": {}}),
            dict(canAcceptDirectInput=None),
            dict(status=dict(type="active", activeFlags=["waitingOnApproval"])),
            dict(status=dict(type="active", activeFlags=["waitingOnUserInput"])),
            dict(cwd="/different"),
            dict(environments=[]),
            dict(ephemeral=True),
        ):
            self.assertFalse(_root_thread({**t, **changes}, "/root"))
