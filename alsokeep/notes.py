"""Private, durable notes. Nothing here tails a conversation or retries a write."""

import hashlib
import json
import os
import re
import shlex
import sqlite3
import stat
import time
import unicodedata
from pathlib import Path
from uuid import uuid4

from . import evidence
from .transport import Client, Refused, Target, Unavailable

STATES = {
    "draft": "Local draft. Nothing sent.",
    "closed": "Target no longer active or eligible. Nothing sent.",
    "rejected": "Codex refused this turn. No retry.",
    "unknown": "Delivery unknown. Check the original session. Never resent.",
    "accepted": "Accepted by Codex for this turn. Reading and implementation are unconfirmed.",
    "manual": "Prepared for manual paste. Delivery and target are unconfirmed.",
}


def home():
    return (
        Path(os.environ.get("ALSOKEEP_HOME") or Path.home() / ".local/state/alsokeep")
        .expanduser()
        .absolute()
    )


def private_dir(path):
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    s = path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise ValueError(f"Use a private directory you own (mode 700): {path}")
    return path


def normalize(text):
    text = unicodedata.normalize("NFC", text.strip())
    if not text or len(text.encode("utf-8")) > 4096 or not text.isprintable():
        raise ValueError("Use one plain line of context up to 4096 UTF-8 bytes.")
    return text


def _unpack(row):
    d = dict(row)
    for k in ("pin", "binding"):
        d[k] = json.loads(d[k])
    return d


class Book:
    """One local SQLite database. A committed claim is never a draft again."""

    def __init__(self, path=None):
        path = private_dir(path or home()) / "notes.sqlite3"
        if path.is_symlink():
            raise ValueError("Refusing a linked notes database.")
        if path.exists():
            s = path.lstat()
            if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_nlink != 1:
                raise ValueError("Refusing a foreign notes database.")
        self.db = sqlite3.connect(path, timeout=4)
        os.chmod(path, 0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA secure_delete = ON")
        self.db.execute("PRAGMA synchronous = FULL")
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS notes (
              id TEXT PRIMARY KEY, root TEXT NOT NULL, binding TEXT NOT NULL,
              text TEXT NOT NULL, pin TEXT NOT NULL, created REAL NOT NULL,
              attempted REAL, state TEXT NOT NULL, fingerprint TEXT UNIQUE
            )""")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()

    def create(self, root, target, text, pin):
        text = normalize(text)
        binding = target.binding() if target else None
        if binding and binding["root"] != str(root):
            raise ValueError("The note belongs to a different project.")
        # Identical requests for the same turn stay idempotent even after an
        # uncertain response, a process restart or a test-file edit.
        fields = [binding, text, pin["test"], pin["watches"]]
        key = (
            hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest() if binding else None
        )
        uid = str(uuid4())
        with self.db:
            inserted = self.db.execute(
                "INSERT INTO notes VALUES(?,?,?,?,?,?,NULL,?,?) ON CONFLICT(fingerprint) DO NOTHING",
                (
                    uid,
                    str(root),
                    json.dumps(binding),
                    text,
                    json.dumps(pin),
                    time.time(),
                    "draft" if binding else "manual",
                    key,
                ),
            ).rowcount
            row = self.db.execute(
                "SELECT * FROM notes WHERE id=? OR fingerprint=?", (uid, key)
            ).fetchone()
        return _unpack(row), bool(inserted)

    def items(self, root, prefix=None):
        if prefix and not re.fullmatch(r"[a-f0-9-]{6,36}", prefix):
            raise ValueError("Use the note ID shown by status.")
        found = self.db.execute(
            "SELECT * FROM notes WHERE root=? AND id LIKE ? ORDER BY created DESC",
            (str(root), (prefix or "") + "%"),
        ).fetchall()
        if prefix and len(found) != 1:
            raise ValueError("Use one unambiguous note ID in this project.")
        return [_unpack(r) for r in found]

    def _transition(self, uid, old, new):
        if (old, new) not in {
            ("draft", "closed"),
            ("draft", "unknown"),
            ("unknown", "accepted"),
            ("unknown", "rejected"),
        }:
            raise ValueError("Unsupported transition.")
        with self.db:
            changed = self.db.execute(
                "UPDATE notes SET state=?, attempted=CASE WHEN ?='unknown' THEN ? ELSE attempted END "
                "WHERE id=? AND state=?",
                (new, new, time.time(), uid, old),
            ).rowcount
        return changed == 1

    def discard(self, row, purge=False):
        if purge and row["state"] in ("unknown", "accepted", "manual"):
            evidence.remove_receipt(Path(row["root"]), row["id"])
        with self.db:
            allowed = "" if purge else " AND state IN ('draft','closed','rejected')"
            changed = self.db.execute(
                "DELETE FROM notes WHERE id=? AND state=?" + allowed, (row["id"], row["state"])
            ).rowcount
            if not changed:
                raise ValueError("Only an unsent local note can be withdrawn.")


def recorder(entry, uid, test, watches):
    """Produce a command for the agent, never a command to run from status."""
    cmd = ["python3", "-I", str(Path(entry).resolve()), "record", uid, test]
    for name in watches:
        cmd.append("--watch=" + name)
    return shlex.join(cmd)


def compose(row, entry):
    pin = row["pin"]
    check = recorder(entry, row["id"], pin["test"] or "TEST_ID", pin["watches"] or ["SOURCE_FILE"])
    instructions = []
    if not pin["test"]:
        instructions.append("replace TEST_ID with one focused unittest (module.Class.test_method)")
    if not pin["watches"]:
        instructions.append("replace SOURCE_FILE with the relative implementation path")
    how = ("Please " + " and ".join(instructions) + ". ") if instructions else ""
    return (
        "Additional context for this task. Finish the current safe step and keep the original goal.\n"
        + row["text"]
        + "\n"
        "Verify both. For this addition, run the following in the project root within existing permissions. "
        + how
        + "If unsuitable, report the gap. Include results in your normal final answer.\n"
        + check
    )


def deliver(book, row, entry, connect=Client):
    """One bounded attempt. Connection failure before the claim leaves a local draft."""
    if row["state"] != "draft":
        return row
    target = Target(**row["binding"])
    root = Path(row["root"])
    message = compose(row, entry)
    uid = row["id"]
    with connect(target.socket) as client:
        current = client.target(root, target.thread)
        if current is None or current.binding() != target.binding():
            book._transition(uid, "draft", "closed")
        elif book._transition(uid, "draft", "unknown"):
            # A crash at any point past this commit must not trigger replay.
            try:
                client.steer(target, uid, message)
            except Refused as exc:
                if exc.code in (-32600, -32601, -32602):
                    book._transition(uid, "unknown", "rejected")
            except (Unavailable, OSError, TimeoutError):
                pass
            else:
                book._transition(uid, "unknown", "accepted")
    return book.items(root, uid)[0]


def report(row):
    pin = row["pin"]
    binding = row["binding"] or {}
    check = dict(
        state="open", detail="No test requested yet.", test=pin["test"], watches=pin["watches"]
    )
    if row["state"] in ("accepted", "unknown", "manual"):
        check = evidence.inspect_receipt(
            Path(row["root"]), row["id"], pin, binding.get("thread"), row["attempted"] or row["created"]
        )
    return dict(
        id=row["id"],
        note=row["text"],
        created=row["created"],
        delivery=row["state"],
        thread=binding.get("thread"),
        turn=binding.get("turn"),
        check=check,
        selection="pinned" if pin["test"] else "agent-selected",
    )
