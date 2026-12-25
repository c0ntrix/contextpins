"""Start the normal Codex terminal on a dedicated local socket, or select an existing one."""

import hashlib
import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path
from uuid import uuid4

from .notes import home, private_dir
from .transport import Client, Unavailable, endpoint


def _prefix(root):
    return hashlib.sha256(os.fsencode(str(root))).hexdigest()[:16]


def sockets(root, explicit=None, shared=False):
    if explicit is not None:
        if not explicit.strip():
            raise ValueError("An explicit socket needs a path.")
        return [Path(explicit).expanduser().absolute()]
    if shared:
        location = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        return [location / "app-server-control/app-server-control.sock"]
    base = home() / "sessions"
    if not base.exists():
        return []
    return sorted(private_dir(base).glob(f"{_prefix(root)}-*.sock"))


def discover(root, explicit=None, shared=False, *, skipped=None):
    targets = []
    for path in sockets(root, explicit, shared):
        if not (explicit or shared) and not path.is_socket():
            continue
        try:
            with Client(path) as client:
                targets.extend(client.discover(root))
        except Unavailable:
            if explicit or shared or skipped is None:
                raise
            skipped.append(path)
    return sorted(targets, key=lambda t: (t.started, t.key))


def label_for(socket):
    match = re.fullmatch(r"[a-f0-9]{16}-[a-f0-9]{12}-([a-zA-Z0-9_-]{1,24})\.sock", Path(socket).name)
    return match[1] if match else None


def _close(process, *, server=False):
    """Reap only this launcher's own children, even while a turn is draining."""
    if process is None or process.poll() is not None:
        return
    for grace in (1.5, 3.5) if server else (5,):
        process.terminate()
        try:
            process.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            # A second TERM lets Codex stop draining and remove its socket.
            continue
    process.kill()
    process.wait()


def start(root, label=None):
    if label is not None and not re.fullmatch(r"[a-zA-Z0-9_-]{1,24}", label):
        raise ValueError("Choose a short label with 1–24 letters, numbers, dashes or underscores.")
    codex = shutil.which("codex")
    if not codex:
        raise ValueError("Codex CLI is required for a live session. Install it separately.")
    base = private_dir(private_dir(home()) / "sessions")
    suffix = "-" + label if label else ""
    sock = base / f"{_prefix(root)}-{uuid4().hex[:12]}{suffix}.sock"
    address = "unix://" + str(sock)
    # No bootstrap, daemon replacement, remote control, new prompt or auth override.
    server = subprocess.Popen(
        [codex, "--no-daemon", "app-server", "--listen", address],
        cwd=root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    ui = None

    def on_close(signum, _frame):
        raise SystemExit(128 + signum)

    previous = {sig: signal.signal(sig, on_close) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        until = time.monotonic() + 10
        while not sock.is_socket():
            if server.poll() is not None or time.monotonic() >= until:
                raise Unavailable("Dedicated server unavailable. Check your Codex CLI version.")
            time.sleep(0.025)
        endpoint(sock)
        with Client(sock):
            pass
        if label:
            print(f"Session [{label}]")
        print("Open a second terminal here and run contextpins note while Codex works.", flush=True)
        ui = subprocess.Popen([codex, "--remote", address, "-C", str(root)], cwd=root)
        while True:
            try:
                return ui.wait()
            except KeyboardInterrupt:
                # The foreground Codex UI receives Ctrl+C as well.
                if ui.poll() is not None:
                    return ui.returncode
    finally:
        previous[signal.SIGINT] = signal.getsignal(signal.SIGINT)
        for sig in previous:
            signal.signal(sig, signal.SIG_IGN)
        try:
            try:
                _close(ui)
            finally:
                _close(server, server=True)
            if sock.is_symlink() and not sock.exists():
                sock.unlink(missing_ok=True)
        finally:
            for sig, old in previous.items():
                signal.signal(sig, old)
