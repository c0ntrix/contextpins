"""Run fresh local real-agent / scripted-model trials. See docs/experiments.md."""

import argparse
import json
import random
import shutil
import sys
import tempfile
import time
from pathlib import Path

from contextpins.demo import prepare
from contextpins.evidence import make_pin
from contextpins.install import install
from contextpins.notes import Book, compose, deliver, report

from .fixture import Fixture, Script
from .peer import send_channel
from .runtime import runtime, wait_until
from .scenarios import CASES, CONTEXT, PROOF
from .shared import shared, single_target

DEFAULT = ("none", "steer", "context", "proof", "queue", "contextpins")
FAULTS = ("double", "ignore", "drop-goal", "lucky", "inject", "ignored-note", "double-click")
PEERS = ("pi-steer", "pi-follow")
PRODUCT = ("contextpins", "ignored-note", "double-click")


def milliseconds(seconds):
    return round(seconds * 1000, 2)


def trial(
    case, kind, repeat=0, codex=None, pi=None, delay=None, channel=None, peer_python=None, entry=None
):
    if delay is None:
        delay = (0, 0.08, 0.22)[repeat % 3]
    entry = entry or Path(__file__).resolve().parents[1] / "run"
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        work = root / "work"
        work.mkdir()
        case.setup(work)
        if kind in PRODUCT:
            entry = install(work / "bin", Path(entry).resolve())
        start = time.monotonic()
        script = Script(case, work, fault="ignore" if kind == "ignored-note" else kind)
        server = Fixture(script)
        context = (
            runtime(root, server, kind, codex, pi)
            if kind in PEERS
            else shared(root, server.url, binary=codex)
        )
        with server, context as agent:
            version = None if kind in PEERS else agent.info["userAgent"].split("/")[1].split()[0]
            agent.start(case.prompt)
            progress = work / "progress"
            wait_until(
                lambda: progress.exists() and progress.read_text() == "start\n", label="live gated test"
            )
            picked = time.monotonic()
            target = single_target(agent) if kind in PRODUCT else None
            selection_ms = milliseconds(time.monotonic() - picked) if target else None
            time.sleep(delay)
            prefix = {"context": CONTEXT + " ", "proof": PROOF + " "}.get(kind, "")
            note = prefix + case.note
            if len(script.calls) != 1 or progress.read_text() != "start\n":
                raise RuntimeError("Not inside the tool window")
            sent = time.monotonic()
            replies = []
            wire_length = None
            if target:
                with Book(root / "state") as book:
                    pin = make_pin(work, None, [])
                    draft, _ = book.create(work, target, note, pin)
                    prepare(script, draft, entry)
                    wire_length = len(compose(draft, entry))
                    accepted = deliver(book, draft, entry)
                    replies.append(accepted["state"] == "accepted")
                    if kind == "double-click":
                        second, is_new = book.create(work, target, note, pin)
                        if is_new or second["id"] != draft["id"]:
                            raise AssertionError("Duplicate created a different request")
                        deliver(book, second, entry)
            elif kind == "channel":
                replies.append(send_channel(agent, note, channel, peer_python or sys.executable))
            elif kind not in ("none", "lucky"):
                replies.append(agent.send(kind, note))
                if kind == "double":
                    replies.append(agent.send(kind, note))
            ack = time.monotonic()
            time.sleep(0.045)
            released = time.monotonic()
            (work / "release").touch()
            metrics = agent.finish(kind)
            if kind not in PEERS:
                # Check thread and turn separately, even in the retained history.
                started = [
                    event["params"]["turn"]["id"]
                    for event in agent.events
                    if event.get("method") == "turn/started"
                ]
                if not started or started[0] != agent.turn or len(set(started)) != len(started):
                    raise RuntimeError("Unexpected turn identities")
                if any(c["turn"] not in started for c in script.calls):
                    raise RuntimeError("Unknown request turn")
            elapsed = milliseconds(time.monotonic() - start)
            if server.errors:
                raise RuntimeError(str(server.errors))
        receipt = stale = None
        if target:
            with Book(root / "state") as reopened:
                saved = reopened.items(work, draft["id"])[0]
                receipt = report(saved)["check"]["state"]
        calls = script.calls
        user_copies = [c["copies"] for c in calls]
        arrival = next((i for i, n in enumerate(user_copies) if n), None)
        first = calls[arrival] if arrival is not None else None
        same = (
            first["turn"] == agent.turn and first["thread"] == agent.thread
            if first and agent.turn
            else None
        )
        final = (work / "subject.py").read_bytes()
        original, addition = case.holdouts(final)
        initial = (
            case.holdouts(script.first_finish) if script.first_finish != final else (original, addition)
        )
        if target and receipt == "pass":
            (work / "subject.py").write_bytes(final + b"\n# additional change\n")
            stale = report(saved)["check"]["state"]
        return dict(
            codex=version,
            same_thread=(None if kind in PEERS else all(c["thread"] == agent.thread for c in calls)),
            explicit_result=script.explicit_result,
            receipt=receipt,
            after_edit=stale,
            selection_ms=selection_ms,
            wire_chars=wire_length or (len(note) if replies else 0),
            case=case.name,
            kind=kind,
            repeat=repeat,
            offset_ms=milliseconds(delay),
            elapsed_ms=elapsed,
            ack_ms=milliseconds(ack - sent) if replies else None,
            note_ms=milliseconds(first["when"] - sent) if first else None,
            release_to_next_ms=milliseconds(calls[1]["when"] - released) if len(calls) > 1 else None,
            accepts=replies,
            step=progress.read_text().splitlines(),
            copies=user_copies,
            peak=max(user_copies),
            first=arrival + 1 if first else None,
            target=same,
            next_once=(
                len(calls) > 1
                and calls[1]["copies"] == 1
                and max(user_copies) == 1
                and same is not False
            ),
            turns_by_request=[
                None if c["turn"] is None else 1 if c["turn"] == agent.turn else 2 for c in calls
            ],
            goal_present=[c["goal"] for c in calls],
            gate_seen=len(calls) > 1 and calls[1]["gate_result"],
            first_goal=initial[0],
            first_extra=initial[1],
            goal=original,
            extra=addition,
            calls=len(calls),
            auxiliary=script.auxiliary,
            streams_closed=server.closed_early,
            note_chars=len(note) if replies else 0,
            **metrics,
        )


def check(row):
    """Treat intentional faults as useful only if we can detect them."""
    kind = row["kind"]
    missing = kind in ("none", "lucky")
    late = kind in ("queue", "pi-follow")
    tests = {
        "one complete gated command": row["step"] == ["start", "end"] and row["gate_seen"],
        "successful tools": bool(row["tool_exits"]) and not any(x != 0 for x in row["tool_exits"]),
        "all submissions accepted": all(row["accepts"]),
        "copy count": row["peak"] == (0 if missing else 2 if kind == "double" else 1),
        "time of arrival": row["first"] == (None if missing else 4 if late else 2),
        "right turn": row["target"] is (None if kind.startswith("pi-") or missing else kind != "queue"),
        "original goal": row["goal"] == (kind != "drop-goal"),
        "original at first finish": row["first_goal"] == (kind != "drop-goal"),
        "original in requests": len(row["goal_present"]) == row["calls"] and all(row["goal_present"]),
        "task requests": row["calls"] == (5 if late else 3),
        "extra": row["extra"] == (kind not in ("ignore", "none", "ignored-note")),
        "first finish": row["first_extra"]
        == (kind not in ("ignore", "none", "ignored-note", "queue", "pi-follow")),
        "turn count": row["turns"] == (2 if kind == "queue" else 1),
    }
    if kind in PRODUCT:
        tests["expected receipt"] = row["receipt"] == ("open" if kind == "ignored-note" else "pass")
        tests["changed files invalidate"] = row["after_edit"] == (
            None if kind == "ignored-note" else "stale"
        )
        tests["no extra calls"] = row["calls"] == 3 and row["turns"] == 1 and row["user_items"] == 2
    if kind not in PEERS:
        tests["right thread"] = row.get("same_thread") is True
        tests["request turns"] = row["turns_by_request"] == (
            [1, 1, 1, 2, 2] if kind == "queue" else [1, 1, 1]
        )
    if kind in (*PRODUCT, "proof"):
        tests["scripted test summary"] = row["explicit_result"] == (kind != "ignored-note")
    return [label for label, good in tests.items() if not good]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", nargs="+", choices=list(CASES), default=list(CASES))
    parser.add_argument("--kinds", nargs="+", choices=DEFAULT + PEERS + FAULTS + ("channel",))
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--codex", default=shutil.which("codex"))
    parser.add_argument("--pi", help="Path to Pi's dist/bundle/cli.js")
    parser.add_argument("--channel", help="Path to Task Channel's task_channel.py")
    parser.add_argument("--peer-python", help="Python 3.11+ for Task Channel")
    parser.add_argument(
        "--entry", type=Path, help="Use this installed ContextPins executable to record evidence"
    )
    parser.add_argument("--controls", action="store_true")
    parser.add_argument("--seed", type=int, default=932)
    args = parser.parse_args()
    kinds = args.kinds or DEFAULT + (PEERS if args.pi else ()) + (FAULTS if args.controls else ())
    if not args.kinds and args.channel:
        kinds += ("channel",)
    if "channel" in kinds and not args.channel:
        parser.error("Provide --channel /path/to/task_channel.py")
    if any(k in PEERS for k in kinds) and not args.pi:
        parser.error("Pi needs --pi /path/to/cli.js")
    if any(k not in PEERS for k in kinds) and not args.codex:
        parser.error("Test runtime not found. Use --codex.")
    if args.repeat < 1:
        parser.error("Use a positive repeat count")
    failed = 0
    schedule = [(i, name, kind) for i in range(args.repeat) for name in args.cases for kind in kinds]
    random.Random(args.seed).shuffle(schedule)
    for i, name, kind in schedule:
        try:
            row = trial(
                CASES[name],
                kind,
                i,
                args.codex,
                args.pi,
                channel=args.channel,
                peer_python=args.peer_python,
                entry=args.entry,
            )
            row["problems"] = check(row)
        except Exception as error:
            row = dict(
                case=name, kind=kind, repeat=i, problems=[type(error).__name__, str(error)[:350]]
            )
        print(json.dumps(row, sort_keys=True), flush=True)
        if row["problems"]:
            failed += 1
            print(f"{kind} / {name} #{i}: {row['problems']}", file=sys.stderr)
    print(f"{len(schedule)} trials, {failed} unexpected results", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
