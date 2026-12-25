"""An intentionally narrow client for an existing, local Codex app server."""

import hashlib
import json
import os
import stat
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import UUID

from . import VERSION


class Unavailable(Exception):
    """The socket, identity or protocol cannot be relied on."""


class Refused(Unavailable):
    """The server returned a specific request error."""

    def __init__(self, code):
        self.code = code
        super().__init__(f"Codex rejected the request ({code}).")


def _websocket():
    # The source tree has an unmodified pure-Python wheel. The single-file
    # installation includes the same modules at top level inside the zipapp.
    wheel = Path(__file__).resolve().parents[1] / "vendor/websockets-15.0.1-py3-none-any.whl"
    if str(wheel) not in sys.path and wheel.is_file():
        sys.path.insert(0, str(wheel))
    from websockets.sync.client import unix_connect

    return unix_connect


def _identifier(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def _identity(path):
    s = path.stat()
    return f"{s.st_dev}.{s.st_ino}"


def endpoint(path):
    """Codex on macOS advertises a symlink to a protected socket in /private/tmp."""
    alias = Path(path).expanduser().absolute()
    try:
        if alias.lstat().st_uid != os.getuid():
            raise Unavailable("The selected socket alias belongs to another user.")
        real = alias.resolve(strict=True)
        s = real.stat()
        if not stat.S_ISSOCK(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
            raise Unavailable("Use a private Unix socket owned by your account.")
        for parent in (alias.parent, real.parent):
            p = parent.stat()
            if p.st_uid not in (0, os.getuid()) or p.st_mode & 0o022:
                raise Unavailable("Use a socket in an owner-controlled directory.")
        return str(real), f"{_identity(real)}.{s.st_ctime_ns}"
    except (OSError, RuntimeError) as exc:
        raise Unavailable("No local Codex socket here. Check the original session.") from exc


@dataclass(frozen=True)
class Target:
    root: str
    folder_id: str
    socket: str
    instance: str
    thread: str
    turn: str
    started: int
    title: str = ""

    def binding(self):
        data = asdict(self)
        # A supplied display name is ephemeral. In particular, never persist
        # thread previews, messages, item bodies or caller-provided titles.
        del data["title"]
        return data

    @property
    def key(self):
        return hashlib.sha256(json.dumps(self.binding(), sort_keys=True).encode()).hexdigest()[:16]


def _root_thread(t, root):
    if not isinstance(t, dict) or not isinstance(t.get("status"), dict):
        return False
    env = t.get("environments")
    return (
        _identifier(t.get("id"))
        and t.get("cwd") == str(root)
        and t.get("parentThreadId", "missing") is None
        and t.get("attachedToThreadId", "missing") is None
        and t.get("agentRole", "missing") is None
        and t.get("agentNickname", "missing") is None
        and t.get("source") in ("cli", "vscode", "appServer")
        and t.get("ephemeral") is False
        and t.get("canAcceptDirectInput") is True
        and t.get("status", {}).get("type") == "active"
        and t["status"].get("activeFlags") == []
        and isinstance(env, list)
        and len(env) == 1
        and isinstance(env[0], dict)
        and env[0].get("environmentId") == "local"
        and env[0].get("cwd") == str(root)
    )


class Client:
    READ = frozenset(
        {"initialize", "thread/loaded/list", "thread/list", "thread/read", "thread/turns/list"}
    )

    def __init__(self, path, timeout=4):
        self.path = str(Path(path).expanduser().absolute())
        self.timeout = timeout
        self.seq = 0

    def __enter__(self):
        real, self.instance = endpoint(self.path)
        self.ws = None
        try:
            self.ws = _websocket()(
                real,
                uri="ws://localhost/rpc",
                proxy=None,
                compression=None,
                open_timeout=self.timeout,
                close_timeout=0.5,
                max_size=2**21,
            )
            if endpoint(self.path) != (real, self.instance):
                raise Unavailable("The endpoint changed.")
            info = self.read(
                "initialize", clientInfo={"name": "contextpins", "version": VERSION}, capabilities={}
            )
            if info.get("platformFamily") != "unix":
                raise Unavailable("This beta needs a local Unix Codex app server.")
            self.ws.send('{"method":"initialized","params":{}}')
            return self
        except Exception as exc:
            self.__exit__()
            if isinstance(exc, Unavailable):
                raise
            raise Unavailable("Could not open the local Codex connection.") from exc

    def __exit__(self, *_):
        if self.ws:
            try:
                self.ws.close()
            except Exception:
                pass

    def _rpc(self, method, params):
        self.seq += 1
        req = {"id": self.seq, "method": method, "params": params}
        deadline = time.monotonic() + self.timeout
        try:
            self.ws.send(json.dumps(req, ensure_ascii=False))
            while time.monotonic() < deadline:
                d = json.loads(self.ws.recv(timeout=max(0, deadline - time.monotonic())))
                if "method" in d or type(d.get("id")) is not int or d["id"] != self.seq:
                    continue
                if "error" in d and "result" not in d:
                    code = d["error"].get("code")
                    if type(code) is not int:
                        raise Unavailable("Invalid Codex error.")
                    raise Refused(code)
                if "error" in d or not isinstance(d.get("result"), dict):
                    raise Unavailable("Invalid Codex reply.")
                return d["result"]
        except Unavailable:
            raise
        except Exception as exc:
            raise Unavailable("No reliable reply from Codex.") from exc
        raise Unavailable("Timed out waiting for Codex.")

    def read(self, method, **params):
        if method not in self.READ:
            raise ValueError("Method outside the read-only interface")
        return self._rpc(method, params)

    def target(self, root, thread):
        if not _identifier(thread):
            raise Unavailable("Invalid thread identifier.")
        t = self.read("thread/read", threadId=thread, includeTurns=False).get("thread")
        if not isinstance(t, dict):
            raise Unavailable("Unexpected thread metadata.")
        if t.get("id") != thread or not _root_thread(t, root):
            return None
        turns = self.read(
            "thread/turns/list", threadId=thread, itemsView="notLoaded", sortDirection="desc", limit=2
        ).get("data")
        if not isinstance(turns, list) or not all(isinstance(t, dict) for t in turns):
            raise Unavailable("Unexpected turn metadata.")
        if not turns or len(turns) > 2:
            return None
        head = turns[0]
        if (
            head.get("status") != "inProgress"
            or not _identifier(head.get("id"))
            or head.get("itemsView") != "notLoaded"
            or head.get("items") != []
            or head.get("rootTurnId") not in (None, head["id"])
            or type(head.get("startedAt")) is not int
            or not 0 < head["startedAt"] < 2**34
            or any(old.get("status") not in ("completed", "failed", "interrupted") for old in turns[1:])
        ):
            return None
        return Target(
            str(root),
            _identity(root),
            self.path,
            self.instance,
            thread,
            head["id"],
            head["startedAt"],
            t["name"] if isinstance(t.get("name"), str) else "",
        )

    def discover(self, root):
        """Filter by cwd on the server. No all-thread transcript or item reads."""
        loaded = self.read("thread/loaded/list", limit=100)
        if loaded.get("nextCursor"):
            raise Unavailable("Too many loaded threads. Use a dedicated Codex socket.")
        ids = loaded.get("data")
        if not isinstance(ids, list) or len(ids) > 100 or not all(_identifier(s) for s in ids):
            raise Unavailable("Unexpected thread identifiers.")
        if not ids:
            return []
        page = self.read(
            "thread/list",
            includedThreadIds=ids,
            cwd=str(root),
            sourceKinds=[],
            modelProviders=[],
            useStateDbOnly=True,
            limit=100,
        )
        if page.get("nextCursor") or not isinstance(page.get("data"), list):
            raise Unavailable("Incomplete list of tasks.")
        safe_ids = {
            t["id"]
            for t in page["data"]
            if isinstance(t, dict)
            and isinstance(t.get("status"), dict)
            and t.get("cwd") == str(root)
            and t.get("id") in ids
            and t.get("parentThreadId") is None
            and t.get("attachedToThreadId") is None
            and t.get("status", {}).get("type") == "active"
        }
        return [t for tid in sorted(safe_ids) if (t := self.target(root, tid))]

    def steer(self, target, note_id, text):
        """Exactly one write, in user role. No retry or fallback method."""
        if self.instance != target.instance or self.path != target.socket:
            raise Unavailable("The selected app server changed.")
        reply = self._rpc(
            "turn/steer",
            {
                "threadId": target.thread,
                "expectedTurnId": target.turn,
                "clientUserMessageId": note_id,
                "input": [{"type": "text", "text": text, "text_elements": []}],
            },
        )
        if reply.get("turnId") != target.turn:
            raise Unavailable("Codex did not confirm the selected turn.")
