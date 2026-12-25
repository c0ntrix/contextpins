"""Test opt-in discovery against fresh Codex default Unix and private stdio servers."""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from lab.fixture import Fixture, Script
from lab.runtime import Codex, provision, wait_until
from lab.scenarios import TREE
from lab.shared import Owner

SOCKET = Path("app-server-control/app-server-control.sock")


def require(ok, label):
    if not ok:
        raise AssertionError(label)


@contextmanager
def owner_at(binary, root, env, mode):
    process = None
    work = root / "work"
    path = Path(env["CODEX_HOME"]) / SOCKET
    try:
        if mode == "stdio":
            owner = Codex(root, env, binary)
        else:
            # Leave the path up to Codex, independent of ContextPins.
            process = subprocess.Popen(
                [binary, "--no-daemon", "app-server", "--listen", "unix://"],
                cwd=work,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            wait_until(lambda: path.is_socket() or process.poll() is not None, label="default socket")
            require(process.poll() is None, "Codex exited early")
            owner = Owner(path, work)
        try:
            yield owner
        finally:
            (work / "release").touch()
            owner.close()
    finally:
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def trial(binary, entry, mode):
    with tempfile.TemporaryDirectory(prefix="pins-existing-") as tmp:
        root = Path(tmp).resolve()
        work, other = root / "work", root / "work/child"
        other.mkdir(parents=True)
        script = Script(TREE, work)
        with Fixture(script) as server:
            env = provision(root, server.url, binary)
            TREE.setup(work)
            if mode == "home":
                env["CODEX_HOME"] = str((root / "codex").rename(root / "home/.codex"))
            client_env = env.copy()
            if mode == "home":
                # Only ContextPins falls back to HOME. Always isolate Codex explicitly.
                del client_env["CODEX_HOME"]

            def cli(*args, cwd=work, expected=0):
                p = subprocess.run(
                    [sys.executable, "-IB", str(entry), *args],
                    cwd=cwd,
                    env=client_env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                require(p.returncode == expected, f"Unexpected {args[0]} exit {p.returncode}")
                return p

            def targets(*args, cwd=work):
                return json.loads(cli("targets", "--json", *args, cwd=cwd).stdout)

            def saved(cwd=work):
                return json.loads(cli("status", "--json", cwd=cwd).stdout)

            with owner_at(binary, root, env, mode) as owner:
                owner.start(TREE.prompt)
                gate = work / "progress"
                wait_until(lambda: gate.exists() and gate.read_text() == "start\n", label="live tool")
                auto = targets()
                require(auto == [], "Unrequested shared lookup")
                path = Path(env["CODEX_HOME"]) / SOCKET
                result = dict(
                    codex=owner.info["userAgent"].split("/")[1].split()[0],
                    mode=mode,
                    default_socket=path.is_socket(),
                    automatic_targets=len(auto),
                )
                if mode == "stdio":
                    missing = cli("targets", "--shared", "--json", expected=2)
                    require("No local Codex socket" in missing.stderr, "Wrong absent socket error")
                    cli("note", "--shared", "--target", "0" * 16, TREE.note, expected=2)
                    require(not path.exists() and not saved(), "Unexpected socket or local note")
                    result.update(shared_exit=missing.returncode, saved_notes=0)
                else:
                    rows = targets("--shared")
                    require(
                        [(r["thread"], r["turn"]) for r in rows] == [(owner.thread, owner.turn)],
                        "Shared lookup did not match the live turn",
                    )
                    require(targets("--socket", str(path)) == rows, "Explicit socket mismatch")
                    wrong = targets("--shared", cwd=other)
                    require(wrong == [], "Mismatched directory accepted")
                    note = ["--target", rows[0]["target"], TREE.note]
                    implicit = cli("note", *note, expected=2)
                    mismatch = cli("note", "--shared", *note, cwd=other, expected=2)
                    require(not saved() and not saved(other), "Unexpected note before opt-in")
                    cli("note", "--shared", *note)
                    (record,) = saved()
                    require(
                        (record["thread"], record["turn"], record["delivery"])
                        == (owner.thread, owner.turn, "accepted"),
                        "Unconfirmed delivery to selected turn",
                    )
                    result.update(
                        shared_targets=len(rows),
                        explicit_socket_matches=True,
                        automatic_send_exit=implicit.returncode,
                        child_directory_targets=len(wrong),
                        child_directory_send_exit=mismatch.returncode,
                        delivery=record["delivery"],
                    )
                require(len(script.calls) == 1, "Gate ended prematurely")
                (work / "release").touch()
                metrics = owner.finish("steer")
                require(not server.errors and not server.closed_early, "Loopback error")
                require(gate.read_text() == "start\nend\n", "Command interrupted")
                require(metrics["turns"] == 1 and metrics["tool_exits"] == [0, 0], "Turn failed")
                copies = [c["copies"] for c in script.calls]
                sent = int(mode != "stdio")
                require(copies == [0, sent, sent], "Unexpected note copies")
                require(metrics["user_items"] == 1 + sent, "Unexpected user message count")
                require(
                    all((c["thread"], c["turn"]) == (owner.thread, owner.turn) for c in script.calls),
                    "Unexpected request identity",
                )
                if sent:
                    ended = targets("--shared")
                    require(not ended, "Completed turn still selectable")
                    result.update(completed_targets=len(ended))
                return dict(result, copies=copies, **metrics)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", default="codex")
    parser.add_argument("--entry", type=Path, default=Path(__file__).resolve().parents[1] / "run")
    args = parser.parse_args()
    binary = shutil.which(args.codex)
    if not binary:
        parser.error("Provide --codex or install a local Codex CLI.")
    for mode in ("stdio", "codex_home", "home"):
        row = trial(Path(binary).absolute(), args.entry.resolve(strict=True), mode)
        print(json.dumps(row, sort_keys=True))


if __name__ == "__main__":
    main()
