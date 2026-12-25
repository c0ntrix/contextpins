"""Inject failures around the actual app-server write and check the next request.

Only the owner starts or finishes turns, in a synthetic temporary project.
All model responses are scripted. No shared or user-specified socket is used.
"""

import argparse
import json
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from contextpins.evidence import make_pin
from contextpins.notes import Book, deliver
from contextpins.transport import Client, Unavailable

from .fixture import Fixture, Script, count_note
from .runtime import message, wait_until
from .scenarios import IMPORT
from .shared import shared, single_target

ENTRY = Path(__file__).resolve().parents[1] / "run"
SECOND = "Preserve leading zeroes for old account numbers. [second note]"
CASES = (
    "late",
    "replacement",
    "lost-reply",
    "crash-before",
    "crash-after",
    "two-notes",
    "concurrent",
    "withdraw",
)


class Trace(Script):
    def __init__(self, work):
        super().__init__(IMPORT, work)
        self.notes = []
        self.first_turn = None
        self.second_seen = False

    def decide(self, request, meta):
        if request.get("tools"):
            turn = meta.get("turn_id")
            if self.first_turn is None:
                self.first_turn = turn
            self.notes.append([count_note(request["input"], text) for text in (self.case.note, SECOND)])
            if turn != self.first_turn:
                if not self.second_seen:
                    self.second_seen = True
                    return (
                        "exec_command",
                        dict(cmd="python3 -B next.py", yield_time_ms=30000, login=False),
                    )
                return None, "Replacement done."
        return super().decide(request, meta)


def require(ok, label):
    if not ok:
        raise AssertionError(label)


def crashed_writer(root, row, kind, owner):
    # Simulate an actual process death on either side of one successful RPC.
    source = """
import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from contextpins.notes import Book, deliver
from contextpins.transport import Client
class Crash(Client):
    def steer(self,*args):
        if sys.argv[4]=='crash-after':
            super().steer(*args)
        os._exit(79)
root = Path(sys.argv[2])
with Book(root/'state') as book:
    row, = book.items(root/'work', sys.argv[3])
    deliver(book, row, Path(sys.argv[1])/'run', Crash)
"""
    proc = subprocess.run(
        [sys.executable, "-IB", "-c", source, str(ENTRY.parent), str(root), row["id"], kind],
        cwd=owner.work,
        env=owner.env,
        timeout=10,
    )
    require(proc.returncode == 79, "inject worker failure at the claim boundary")


def trial(kind, codex=None):
    with tempfile.TemporaryDirectory(prefix="pins-race-") as tmp:
        root = Path(tmp).resolve()
        work = root / "work"
        work.mkdir()
        IMPORT.setup(work)
        (work / "next.py").write_text(
            (work / "gate.py")
            .read_text()
            .replace("progress", "progress2")
            .replace("release", "release2")
        )
        trace = Trace(work)
        server = Fixture(trace)
        state = root / "state"
        with server, shared(root, server.url, binary=codex) as owner, Book(state) as book:
            owner.start(IMPORT.prompt)
            gate = work / "progress"
            wait_until(lambda: gate.exists() and gate.read_text() == "start\n", label="live tool")
            target = single_target(owner)
            pin = make_pin(work, None, [])
            row, _ = book.create(work, target, IMPORT.note, pin)
            lost = []

            def complete():
                (work / "release").touch()
                return owner.finish("steer")

            class Between(Client):
                def steer(self, *args):
                    # Normal eligibility checks have succeeded and the SQLite claim is durable.
                    if kind in ("late", "replacement"):
                        complete()
                    if kind == "replacement":
                        turn = owner.rpc(
                            "turn/start", threadId=owner.thread, input=message("New explicit task")
                        )["turn"]["id"]
                        require(turn != target.turn, "replacement must have a different id")
                        next_gate = work / "progress2"
                        wait_until(
                            lambda: next_gate.exists() and next_gate.read_text() == "start\n",
                            label="new live tool",
                        )
                    if kind == "lost-reply":
                        read = self.ws.recv

                        def lose(*a, **kw):
                            raw = read(*a, **kw)
                            item = json.loads(raw)
                            if (
                                item.get("id") == self.seq
                                and item.get("result", {}).get("turnId") == target.turn
                            ):
                                lost.append(True)
                                self.ws.close()
                                raise Unavailable("Reply dropped before client decoding")
                            return raw

                        self.ws.recv = lose
                    return super().steer(*args)

            if kind.startswith("crash-"):
                crashed_writer(root, row, kind, owner)
            elif kind == "withdraw":
                book.discard(row)
            elif kind == "concurrent":
                barrier = threading.Barrier(4)

                def click(_):
                    with Book(state) as duplicate:
                        candidate, new = duplicate.create(work, target, IMPORT.note, pin)
                        require(not new and candidate["id"] == row["id"], "deduplicate")
                        barrier.wait(timeout=4)
                        deliver(duplicate, candidate, ENTRY)

                with ThreadPoolExecutor(4) as pool:
                    list(pool.map(click, range(4)))
            else:
                deliver(book, row, ENTRY, Between)
                if kind == "two-notes":
                    second, _ = book.create(work, target, SECOND, pin)
                    deliver(book, second, ENTRY)
            with Book(state) as restarted:
                records = restarted.items(work)
                states = [r["state"] for r in records]
                for r in records:
                    deliver(restarted, r, ENTRY)
            if kind == "replacement":
                (work / "release2").touch()
                metrics = owner.finish("steer")
            elif kind == "late":
                metrics = owner.metrics()
            else:
                metrics = complete()
            require(bool(lost) == (kind == "lost-reply"), "drop confirmed reply")
            require(not server.errors, "fixture error")
            expected_states = {
                "withdraw": [],
                "replacement": ["rejected"],
                "late": ["rejected"],
                "two-notes": ["accepted", "accepted"],
                "concurrent": ["accepted"],
            }.get(kind, ["unknown"])
            expected = [
                int(kind in ("lost-reply", "crash-after", "concurrent", "two-notes")),
                int(kind == "two-notes"),
            ]
            result = dict(
                kind=kind,
                states=states,
                copies=trace.notes,
                turns=metrics["turns"],
                gate=gate.read_text().splitlines(),
                exits=metrics["tool_exits"],
                users=metrics["user_items"],
                lost_confirmation=bool(lost),
            )
            issues = []
            if states != expected_states:
                issues.append("durable states")
            if trace.notes != [[0, 0], expected, expected] + (
                [[0, 0], [0, 0]] if kind == "replacement" else []
            ):
                issues.append("unexpected note counts")
            if result["gate"] != ["start", "end"] or any(x != 0 for x in result["exits"]):
                issues.append("command")
            if result["turns"] != (2 if kind == "replacement" else 1):
                issues.append("unexpected turn")
            if result["users"] != result["turns"] + sum(expected):
                issues.append("unexpected user item")
            result["problems"] = issues
            return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    parser.add_argument("--codex")
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("Use a positive repeat count")
    failed = 0
    for i in range(args.repeat):
        for kind in args.cases:
            result = trial(kind, args.codex)
            result["repeat"] = i
            failed += bool(result["problems"])
            print(json.dumps(result, sort_keys=True), flush=True)
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
