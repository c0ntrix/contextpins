"""Start the normal Codex terminal on a dedicated local socket, or select an existing one."""

import hashlib
import os
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

from .notes import home, private_dir
from .transport import Client, Unavailable, endpoint


def _prefix(root):
    return hashlib.sha256(os.fsencode(str(root))).hexdigest()[:16]


def sockets(root, explicit=None, shared=False):
    if explicit:
        return [Path(explicit).expanduser().absolute()]
    if shared:
        location = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        return [location / "app-server-control/app-server-control.sock"]
    base = home() / "sessions"
    if not base.exists():
        return []
    return sorted(private_dir(base).glob(f"{_prefix(root)}-*.sock"))


def discover(root, explicit=None, shared=False):
    targets = []
    for path in sockets(root, explicit, shared):
        if not (explicit or shared) and not path.is_socket():
            continue
        with Client(path) as client:
            targets.extend(client.discover(root))
    return sorted(targets, key=lambda t: (t.started, t.key))


def start(root):
    codex = shutil.which("codex")
    if not codex:
        raise ValueError("Codex CLI is required for a live session. Install it separately.")
    base = private_dir(private_dir(home()) / "sessions")
    sock = base / f"{_prefix(root)}-{uuid4().hex[:12]}.sock"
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
    try:
        until = time.monotonic() + 10
        while not sock.is_socket():
            if server.poll() is not None or time.monotonic() >= until:
                raise Unavailable("Dedicated server unavailable. Check your Codex CLI version.")
            time.sleep(0.025)
        endpoint(sock)
        with Client(sock):
            pass
        print("Open a second terminal here and run alsokeep note while Codex works.", flush=True)
        ui = subprocess.Popen([codex, "--remote", address, "-C", str(root)], cwd=root)
        while True:
            try:
                return ui.wait()
            except KeyboardInterrupt:
                # The foreground Codex UI receives Ctrl+C as well.
                if ui.poll() is not None:
                    return ui.returncode
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
        if sock.is_symlink() and not sock.exists():
            sock.unlink(missing_ok=True)
