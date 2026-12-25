"""Run fresh local real-agent / scripted-model trials. See docs/experiments.md."""

import argparse
import json
import random
import shutil
import sys
import tempfile
import time
from pathlib import Path

from .fixture import Fixture, Script
from .runtime import runtime, wait_until
from .scenarios import CASES, CONTEXT, PROOF

DEFAULT = ("none", "steer", "context", "proof", "queue")
FAULTS = ("double", "ignore", "drop-goal", "lucky", "inject")
PEERS = ("pi-steer", "pi-follow")


def milliseconds(seconds):
    return round(seconds * 1000, 2)


def trial(case, kind, repeat=0, codex=None, pi=None, delay=None):
    if delay is None:
        delay = (0, 0.08, 0.22)[repeat % 3]
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        work = root / "work"
        work.mkdir()
        case.setup(work)
        script = Script(case, work, fault=kind)
        with Fixture(script) as server, runtime(root, server, kind, codex, pi) as agent:
            agent.start(case.prompt)
            progress = work / "progress"
            wait_until(
                lambda: progress.exists() and progress.read_text() == "start\n", label="live gated test"
            )
            time.sleep(delay)
            prefix = {"context": CONTEXT + " ", "proof": PROOF + " "}.get(kind, "")
            note = prefix + case.note
            if len(script.calls) != 1 or progress.read_text() != "start\n":
                raise RuntimeError("Not inside the tool window")
            sent = time.monotonic()
            replies = []
            if kind not in ("none", "lucky"):
                replies.append(agent.send(kind, note))
                if kind == "double":
                    replies.append(agent.send(kind, note))
            ack = time.monotonic()
            time.sleep(0.045)
            released = time.monotonic()
            (work / "release").touch()
            metrics = agent.finish(kind)
            elapsed = milliseconds(time.monotonic() - start)
            if server.errors:
                raise RuntimeError(str(server.errors))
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
        return dict(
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
        "time of arrival": (
            row["first"] is None if missing else row["first"] > 2 if late else row["first"] == 2
        ),
        "right turn": row["target"] is (None if kind.startswith("pi-") or missing else kind != "queue"),
        "original goal": row["goal"] == (kind != "drop-goal"),
        "extra": row["extra"] == (kind not in ("ignore", "none")),
        "first finish": row["first_extra"] == (kind not in ("ignore", "none", "queue", "pi-follow")),
        "turn count": row["turns"] == (2 if kind == "queue" else 1),
    }
    return [label for label, good in tests.items() if not good]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", nargs="+", choices=list(CASES), default=list(CASES))
    parser.add_argument("--kinds", nargs="+", choices=DEFAULT + PEERS + FAULTS)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--codex", default=shutil.which("codex"))
    parser.add_argument("--pi", help="Path to Pi's dist/bundle/cli.js")
    parser.add_argument("--controls", action="store_true")
    parser.add_argument("--seed", type=int, default=932)
    args = parser.parse_args()
    kinds = args.kinds or DEFAULT + (PEERS if args.pi else ()) + (FAULTS if args.controls else ())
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
            row = trial(CASES[name], kind, i, args.codex, args.pi)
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
