"""Private, durable notes. Nothing here tails a conversation or retries a write."""

import fcntl
import hashlib
import json
import os
import re
import shlex
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from . import evidence
from .transport import Client, Refused, Target, Unavailable, _identity

STATES = {
    "draft": "Local draft. Nothing sent.",
    "closed": "Target no longer active or eligible. Nothing sent.",
    "rejected": "Codex refused this turn. No retry.",
    "unknown": "Delivery unknown. Check the original session. Never resent.",
    "accepted": "Accepted by Codex for this turn. Reading and implementation are unconfirmed.",
    "manual": "Prepared for manual paste. Delivery and target are unconfirmed.",
}


def home():
    custom = os.environ.get("CONTEXTPINS_HOME")
    path = Path(custom or Path.home() / ".local/state/contextpins").expanduser().absolute()
    resolved = path.resolve()
    if resolved.is_relative_to(Path.cwd().resolve()) or any(
        (p / ".git").exists() for p in (resolved, *resolved.parents)
    ):
        raise ValueError("Set CONTEXTPINS_HOME outside your project and other Git checkouts.")
    return path


def private_dir(path):
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    s = path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise ValueError(f"Use a private directory you own (mode 700): {path}")
    return path


def normalize(text):
    # Combining characters in paths and data can be significant.
    text = text.strip(" ")
    if not text or len(text.encode("utf-8")) > 4096 or not text.isprintable():
        raise ValueError("Use one plain line of context up to 4096 UTF-8 bytes.")
    return text


def _unpack(row):
    d = dict(row)
    for k in ("pin", "binding"):
        d[k] = json.loads(d[k])
    return d


def _belongs(row, root):
    expected = row["pin"].get("folder_id") or (row["binding"] or {}).get("folder_id")
    return row["root"] == str(root) and expected == _identity(root)


class Book:
    """One local SQLite database. A committed claim is never a draft again."""

    def __init__(self, path=None):
        path = private_dir(path or home()) / "notes.sqlite3"
        self.directory = path.parent
        self.rechecks = self.directory / "rechecks"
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

    @contextmanager
    def guard(self, purge=False):
        # A concurrent forget must never erase the one-send claim mid-flight.
        fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            try:
                fcntl.flock(fd, (fcntl.LOCK_EX if purge else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("A local send or deletion is in progress. Check status.") from None
            yield
        finally:
            os.close(fd)

    def create(self, root, target, text, pin):
        text = normalize(text)
        binding = target.binding() if target else None
        pin = dict(pin, folder_id=_identity(root))
        if binding and (binding["root"] != str(root) or binding["folder_id"] != pin["folder_id"]):
            raise ValueError("The note belongs to a different project.")
        # Identical requests for the same turn stay idempotent even after an
        # uncertain response, a process restart or a test-file edit.
        # Two socket aliases to the same turn still describe a single send.
        scope = [binding[k] for k in ("root", "folder_id", "thread", "turn")] if binding else None
        fields = [scope, text, pin["test"], pin["watches"], sorted(pin.get("fixtures", {}))]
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
        if prefix is not None and not re.fullmatch(r"[a-f0-9-]{6,36}", prefix):
            raise ValueError("Use the note ID shown by status.")
        found = self.db.execute(
            "SELECT * FROM notes WHERE root=? AND id LIKE ? ORDER BY created DESC",
            (str(root), (prefix or "") + "%"),
        ).fetchall()
        rows = [r for raw in found if _belongs((r := _unpack(raw)), root)]
        if prefix is not None and len(rows) != 1:
            raise ValueError("Use one unambiguous note ID in this project.")
        return rows

    def short_id(self, row):
        uid = row["id"]
        matches = self.db.execute(
            "SELECT id FROM notes WHERE root=? AND id LIKE ? AND id!=?",
            (row["root"], uid[:8] + "%", uid),
        ).fetchall()
        digits = 8
        while digits < len(uid) and any(m[0].startswith(uid[:digits]) for m in matches):
            digits += 1
        return uid[:digits]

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
        root = Path(row["root"])
        if not _belongs(row, root):
            raise ValueError("Project directory changed. Nothing removed.")
        retained = False
        with self.guard(purge), self.db:
            allowed = "" if purge else " AND state IN ('draft','closed','rejected')"
            changed = self.db.execute(
                "DELETE FROM notes WHERE id=? AND state=?" + allowed, (row["id"], row["state"])
            ).rowcount
            if not changed:
                raise ValueError("Only an unsent local note can be withdrawn.")
            if purge and row["state"] in ("unknown", "accepted", "manual"):
                for storage in (None, self.rechecks):
                    try:
                        evidence.remove_receipt(root, row["id"], storage=storage)
                    except (ValueError, OSError, RecursionError):
                        retained = True
        return retained


def project_key(root, uid):
    """Make an accidental paste into a different checkout fail before test import."""
    data = json.dumps([str(root.resolve()), _identity(root), uid]).encode()
    return hashlib.sha256(data).hexdigest()[:24]


def recorder(entry, uid, test, watches, *, root=None, thread=None, sha=None, fixtures=None):
    """Produce a command for the agent, never a command to run from status."""
    script = Path(entry).resolve()
    if not str(script).isprintable():
        raise ValueError("Use an installation path without control characters.")
    if root and script.is_relative_to(root):
        location = shlex.quote("./" + str(script.relative_to(root)))
    elif script.is_relative_to(Path.home()):
        location = '"$HOME"/' + shlex.quote(str(script.relative_to(Path.home())))
    else:
        location = shlex.quote(str(script))
    cmd = ["record", uid, test]
    if root:
        cmd.append("--project-key=" + project_key(root, uid))
    if thread:
        cmd.append("--expect-thread=" + thread)
    if sha:
        cmd.append("--test-sha256=" + sha)
    for name in watches:
        cmd.append("--watch=" + name)
    for name, digest in (fixtures or {}).items():
        cmd.append("--fixture-check=" + digest + ":" + name)
    return "python3 -I " + location + " " + shlex.join(cmd)


def compose(row, entry):
    pin = row["pin"]
    check = recorder(
        entry,
        row["id"],
        pin["test"] or "TEST_ID",
        pin["watches"] or ["SOURCE_FILE"],
        root=Path(row["root"]),
        thread=(row["binding"] or {}).get("thread"),
        sha=pin["test_sha256"],
        fixtures=pin.get("fixtures"),
    )
    instructions = [
        "After the last edit, check both goals. Name each check and its result or gap in your final answer.",
        "For this addition, run in the project root within current permissions.",
    ]
    if not pin["test"]:
        instructions.append("Replace TEST_ID with one focused unittest (module.Class.test_method).")
    if not pin["watches"]:
        instructions.append(
            "Replace SOURCE_FILE with the implementation path."
        )
    instructions.append("Keep the listed files. Append --watch for related files such as local imports.")
    if pin.get("fixtures"):
        instructions.append(
            "Keep --fixture-check unchanged. Do not repeat its paths in --watch. "
            "Have the test open each pinned input in Python and assert the behavior on its contents."
        )
    return (
        "Additional context. Finish the current safe step and keep the original goal.\n"
        + row["text"]
        + "\n"
        + " ".join(instructions)
        + "\n"
        + check
    )


def deliver(book, row, entry, connect=Client):
    """One bounded attempt. Connection failure before the claim leaves a local draft."""
    if row["state"] != "draft":
        return row
    with book.guard():
        return _attempt(book, row, entry, connect)


def _attempt(book, row, entry, connect):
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


def report(row, rechecks=None):
    if not _belongs(row, Path(row["root"])):
        raise ValueError("The original project directory changed.")
    pin = row["pin"]
    binding = row["binding"] or {}
    check = dict(state="open", detail="No test recorded.", test=pin["test"], watches=pin["watches"])
    local_check = None
    if row["state"] in ("accepted", "unknown", "manual"):
        check = evidence.inspect_receipt(
            Path(row["root"]), row["id"], pin, binding.get("thread"), row["attempted"] or row["created"]
        )
        if rechecks is not None:
            local_check = evidence.inspect_receipt(
                Path(row["root"]),
                row["id"],
                pin,
                None,
                row["attempted"] or row["created"],
                storage=rechecks,
            )
    return dict(
        id=row["id"],
        note=row["text"],
        created=row["created"],
        delivery=row["state"],
        thread=binding.get("thread"),
        turn=binding.get("turn"),
        check=check,
        local_check=local_check,
        selection="pinned" if pin["test"] and check.get("test") == pin["test"] else "unpinned",
        pinned_test=pin["test"],
        pinned_watches=sorted(set(pin["watches"]).union(pin.get("fixtures", {})))
        if pin["watches"]
        else [],
        fixtures=sorted(pin.get("fixtures", {})),
    )
