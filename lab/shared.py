"""One real, private app server with an owner and an independent second client."""

import json
import queue
import shutil
import subprocess
import threading
from contextlib import contextmanager

from contextpins.transport import Client, _websocket, endpoint

from .runtime import Codex, provision, wait_until


class Owner(Codex):
    def __init__(self, path, work):
        self.work = work
        self.pending = queue.Queue()
        self.events = []
        self.err = []
        self.counter = 0
        self.ws = _websocket()(
            endpoint(path)[0],
            uri="ws://localhost/rpc",
            proxy=None,
            compression=None,
            open_timeout=5,
            close_timeout=0.5,
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.initialize()

    def _read(self):
        try:
            for raw in self.ws:
                self.pending.put(json.loads(raw))
        except Exception as exc:
            self.err.append(type(exc).__name__)
        finally:
            self.pending.put(None)

    def write(self, obj):
        self.ws.send(json.dumps(obj))

    def close(self):
        self.ws.close()
        self.reader.join(1)


@contextmanager
def shared(root, url, binary=None, configure=None):
    binary = binary or shutil.which("codex")
    env = provision(root, url, binary)
    if configure:
        configure(root, env)
    path = root / "server.sock"
    command = [
        binary,
        "--no-daemon",
        "app-server",
        "--listen",
        "unix://" + str(path),
    ]
    proc = subprocess.Popen(
        command,
        env=env,
        cwd=root / "work",
        stdout=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_until(lambda: path.is_socket() or proc.poll() is not None, label="test socket")
        if proc.poll() is not None:
            raise RuntimeError(f"Local app server exited ({proc.returncode})")
        agent = Owner(path, root / "work")
        try:
            agent.socket = path
            agent.env = env
            yield agent
        finally:
            (root / "work/release").touch()
            agent.close()
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def single_target(owner):
    with Client(owner.socket) as client:
        targets = client.discover(owner.work)
    if len(targets) != 1 or (targets[0].thread, targets[0].turn) != (owner.thread, owner.turn):
        raise AssertionError(f"Expected exactly the active test job, got {len(targets)}")
    return targets[0]
