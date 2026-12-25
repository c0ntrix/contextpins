"""Probe late notes across local compaction with a real, isolated Codex app server.

Run python3 -B -m lab.compaction --repeat 5 from the source checkout. All model
replies and token counts are synthetic. No real account, shell call or subagent
is needed. The test owner handles interruption, history reads and thread resume.
"""

import argparse
import json
import random
import shutil
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

import contextpins
from contextpins.evidence import make_pin
from contextpins.notes import Book, compose, deliver, report
from contextpins.transport import Client, Refused
from lab.fixture import Fixture, Handler, count_note
from lab.runtime import message
from lab.scenarios import TREE
from lab.shared import shared, single_target

# Expected for 0.178.0. Lists count exact copies in normal turn requests only.
# Each value gives the send result, terminal status, original requests, and
# count in saved history and the explicit follow-up request after restart.
EXPECTED = {
    "no-note": ("none", "completed", [0, 0], 0),
    "pre-turn": ("accepted", "completed", [0, 0, 1], 1),
    "post-turn": ("accepted", "completed", [0, 1], 1),
    "post-429": ("accepted", "completed", [0, 1], 1),
    "post-429-twice": ("accepted", "failed", [0], 1),
    "auto": ("accepted", "completed", [0, 1], 1),
    "deferred": ("accepted", "completed", [0, 0, 1], 1),
    "interrupt": ("accepted", "interrupted", [0], 0),
    "interrupt-after": ("accepted", "interrupted", [0, 1], 1),
    "http429": ("accepted", "failed", [0], 1),
    "sse-quota": ("accepted", "failed", [0], 1),
    "manual": ("rejected", "completed", [0], 0),
}
ENTRY = Path(contextpins.__file__).resolve().parents[1] / "run"
SETTLE = 0.15


def first_phase(kind):
    if kind.startswith("post-"):
        return "post_turn"
    return {"pre-turn": "pre_turn", "manual": "standalone_turn"}.get(kind, "mid_turn")


def require(condition, label):
    if not condition:
        raise AssertionError(label)


class Scenario:
    def __init__(self, kind):
        self.kind = kind
        self.calls = []
        self.ready = threading.Event()
        self.release = threading.Event()
        self.arrived = threading.Event()
        self.finish = threading.Event()
        self.note = None

    def configure(self, root, env):
        config = root / "codex/config.toml"
        threshold = 50 if self.kind.startswith("post-") else 0
        text = (
            "model_auto_compact_token_limit=100000\n"
            f"model_post_turn_compact_threshold_percent={threshold}\n"
        ) + config.read_text()
        if self.kind == "deferred":
            text += "\n[features]\ninstant_interrupt=false\n"
        config.write_text(text)
        env.update(
            HTTP_PROXY="http://127.0.0.1:1",
            HTTPS_PROXY="http://127.0.0.1:1",
            NO_PROXY="localhost,127.0.0.1",
        )

    def decide(self, request, meta):
        inputs = request["input"]
        phase = meta.get("compaction", {}).get("phase", "turn")
        copies = count_note(inputs, TREE.note)
        require(copies == (count_note(inputs, self.note) if self.note else 0), "partial note")
        goal = count_note(inputs, TREE.task)
        self.calls.append((meta["thread_id"], meta["turn_id"], phase, copies, goal))
        n = len(self.calls)
        require(n <= 8, "unexpected requests")
        if n == 1:
            if first_phase(self.kind) != "mid_turn":
                return None, "Fixture ready."
            # A read-only, offline tool. Its result requires a continuation.
            require(any(t.get("name") == "list_agent_models" for t in request["tools"]), "tool")
            return "list_agent_models", {}
        if n == 2:
            manual = self.kind == "manual"
            require(meta["request_kind"] == "compaction", "missing compaction")
            require(meta["compaction"]["trigger"] == ("manual" if manual else "auto"), "trigger")
            require(phase == first_phase(self.kind), "compaction phase")
            if phase == "mid_turn":
                require(any(i.get("type") == "function_call_output" for i in inputs), "tool output")
            self.ready.set()
            require(self.release.wait(15), "compaction gate")
            if self.kind.startswith("post-429"):
                return "http429", None
            if self.kind in ("http429", "sse-quota"):
                return self.kind, None
        if n == 3 and self.kind == "post-429-twice":
            require(phase == "pre_turn", "second limit requires another compaction")
            return "http429", None
        if n == 3 and self.kind == "interrupt-after":
            self.arrived.set()
            require(self.finish.wait(15), "continuation gate")
        return None, "Fixture summary." if phase != "turn" else "Fixture complete."


class BoundaryHandler(Handler):
    def event(self, event_type, **data):
        if event_type == "completed" and self.server.index == 1 and self.server.script.kind != "manual":
            data["response"]["usage"] = dict(input_tokens=149990, output_tokens=10, total_tokens=150000)
        super().event(event_type, **data)

    def do_POST(self):
        try:
            require(self.path == "/v1/responses" and "Authorization" not in self.headers, "route/auth")
            size = int(self.headers["Content-Length"])
            require(0 < size < 8_000_000, "request size")
            request = json.loads(self.rfile.read(size))
            meta = json.loads(self.headers["x-codex-turn-metadata"])
            name, value = self.server.script.decide(request, meta)
            self.server.index += 1
            limited = name == "http429"
            self.send_response(429 if limited else 200)
            self.send_header("Content-Type", "application/json" if limited else "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            if limited:
                error = dict(type="usage_limit_reached", code="usage_limit_reached", message="Fixture")
                self.wfile.write(json.dumps(dict(error=error)).encode())
            elif name == "sse-quota":
                error = dict(type="insufficient_quota", code="insufficient_quota", message="Fixture")
                self.event("failed", response=dict(id="resp_2", status="failed", error=error))
            else:
                self.respond(self.server.index, request["model"], name, value)
        except (BrokenPipeError, ConnectionResetError):
            self.server.closed_early += 1
        except Exception as exc:
            self.server.errors.append(type(exc).__name__)
            self.send_error(400)


def terminal(owner):
    # A quick interrupt can deliver turn/completed before the RPC reply.
    def done(event):
        return event.get("method") == "turn/completed" and event["params"]["turn"]["id"] == owner.turn

    event = next((e for e in owner.events if done(e)), None) or owner.receive(done)
    return event["params"]["turn"]


def history(thread, target, uid, note):
    count = 0
    for turn in thread["turns"]:
        for item in turn["items"]:
            if item["type"] != "userMessage":
                continue
            texts = [p.get("text") for p in item["content"] if p["type"] == "text"]
            if any(TREE.note in t for t in texts) or (uid and item.get("clientId") == uid):
                require(turn["id"] == target and uid and item.get("clientId") == uid, "wrong note ID")
                require(texts == [note], "saved note text")
                count += 1
    return count


def observe(root, binary, server):
    scenario = server.script
    kind = scenario.kind
    uid = None
    attempts = []

    class MeasuredClient(Client):
        def steer(self, *args):
            attempts.append(None)
            try:
                super().steer(*args)
            except Refused as exc:
                attempts[-1] = exc.code
                raise

    def start():
        return shared(root, server.url, binary, scenario.configure)

    with start() as owner:
        version = owner.info["userAgent"].split("/")[1].split()[0]
        try:
            owner.start(TREE.task)
            seed_turn = owner.turn
            if kind == "pre-turn":
                require(terminal(owner)["status"] == "completed", "setup")
                owner.turn = owner.rpc(
                    "turn/start",
                    threadId=owner.thread,
                    input=message("Please process the fixture again."),
                )["turn"]["id"]
            if kind == "manual":
                require(terminal(owner)["status"] == "completed", "setup")
                owner.rpc("thread/compact/start", threadId=owner.thread)
                event = owner.receive(lambda e: e.get("method") == "turn/started")
                owner.turn = event["params"]["turn"]["id"]
            require(scenario.ready.wait(10), "compaction not reached")
            target = single_target(owner)
            if kind != "no-note":
                with Book(root / "state") as book:
                    row, _ = book.create(owner.work, target, TREE.note, make_pin(owner.work, None, []))
                    uid = row["id"]
                    scenario.note = compose(row, ENTRY)
                    result = deliver(book, row, ENTRY, connect=MeasuredClient)
            if kind == "interrupt-after":
                scenario.release.set()
                require(scenario.arrived.wait(10), "continuation not reached")
            if kind in ("interrupt", "interrupt-after"):
                owner.rpc("turn/interrupt", threadId=owner.thread, turnId=owner.turn)
            scenario.release.set()
            scenario.finish.set()
            end = terminal(owner)
            time.sleep(SETTLE)
            thread = owner.rpc("thread/read", threadId=owner.thread, includeTurns=True)["thread"]
            saved = history(thread, owner.turn, uid, scenario.note)
            require(len(thread["turns"]) == (2 if kind in ("manual", "pre-turn") else 1), "extra turn")
            prior_count = len(scenario.calls)
        finally:
            scenario.release.set()
            scenario.finish.set()

    with start() as restart:
        restart.thread = owner.thread
        thread = restart.rpc(
            "thread/resume",
            threadId=restart.thread,
            cwd=str(restart.work),
            model="gpt-5.4",
            modelProvider="fixture",
            approvalPolicy="never",
            sandbox="workspace-write",
        )["thread"]
        resumed = history(thread, owner.turn, uid, scenario.note)
        require(thread["id"] == owner.thread and thread["turns"][-1]["id"] == owner.turn, "resume")
        if uid:
            with Book(root / "state") as book:
                stored = book.items(owner.work, uid)[0]
                require(stored["state"] == result["state"], "local state")
                require(report(stored)["check"]["state"] == "open", "false verification")
                # Exercise the public delivery guard again on this stored row.
                deliver(book, stored, ENTRY, connect=MeasuredClient)
        time.sleep(SETTLE)
        quiet = len(scenario.calls) == prior_count
        restart.turn = restart.rpc(
            "turn/start", threadId=owner.thread, input=message("Continue the fixture.")
        )["turn"]["id"]
        follow = restart.turn
        require(terminal(restart)["status"] == "completed", "follow-up")
        thread = restart.rpc("thread/read", threadId=owner.thread, includeTurns=True)["thread"]
        require(history(thread, owner.turn, uid, scenario.note) == resumed, "duplicate history")
        restart.start("Unrelated fixture in the same folder.")
        require(
            restart.thread != owner.thread and terminal(restart)["status"] == "completed", "new thread"
        )

    require(not server.errors, "fixture error")
    initial, recovered, fresh = [], [], []
    for thread, turn, phase, copies, goal in scenario.calls:
        require(goal == int(thread == owner.thread), "original task missing or leaked")
        if thread == owner.thread and turn in (seed_turn, owner.turn):
            # In pre-turn and manual modes the first request sets up prior history.
            require(turn == (owner.turn if initial else seed_turn), "unexpected request turn")
            initial.append([phase, copies])
        elif thread == owner.thread and turn == follow:
            recovered.append([phase, copies])
        elif thread == restart.thread and turn == restart.turn:
            fresh.append([phase, copies])
        else:
            raise AssertionError("unplanned target")
    return dict(
        kind=kind,
        codex=version,
        delivery=result["state"] if uid else "none",
        writes=len(attempts),
        rejection=attempts[0] if attempts else None,
        status=end["status"],
        error=(end.get("error") or {}).get("codexErrorInfo"),
        initial=initial,
        saved=saved,
        resumed=resumed,
        quiet=quiet,
        explicit=recovered,
        fresh=fresh,
    )


def check(row):
    kind = row["kind"]
    delivery, status, copies, saved = EXPECTED[kind]
    initial = [["turn", n] for n in copies]
    initial.insert(1, [first_phase(kind), 0])
    if kind.startswith("post-429"):
        initial.insert(2, ["pre_turn", 0])
    follow = [["turn", saved]]
    if kind == "interrupt" or status == "failed":
        follow.insert(0, ["pre_turn", saved])
    expected = dict(
        delivery=delivery,
        writes=int(kind != "no-note"),
        rejection=-32600 if kind == "manual" else None,
        status=status,
        error="usageLimitExceeded" if status == "failed" else None,
        initial=initial,
        saved=saved,
        resumed=saved,
        quiet=True,
        explicit=follow,
        fresh=[["turn", 0]],
    )
    return [key for key, value in expected.items() if row[key] != value]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--kinds", nargs="+", choices=EXPECTED, default=list(EXPECTED))
    parser.add_argument("--codex", default=shutil.which("codex"))
    parser.add_argument(
        "--summary", action="store_true", help="Group identical traces and count repeats"
    )
    args = parser.parse_args()
    if args.repeat < 1 or not args.codex:
        parser.error("Use a positive repeat count and an installed Codex CLI.")
    args.codex = str(Path(args.codex).resolve())
    schedule = [(i, k) for i in range(args.repeat) for k in args.kinds]
    random.Random(1837).shuffle(schedule)
    failures = 0
    counts = Counter()
    for i, kind in schedule:
        try:
            scenario = Scenario(kind)
            fixture = Fixture(scenario)
            fixture.RequestHandlerClass = BoundaryHandler
            with tempfile.TemporaryDirectory(prefix="pins-") as tmp, fixture as server:
                row = observe(Path(tmp).resolve(), args.codex, server)
                row["problems"] = check(row)
        except Exception as exc:
            # Never include raw requests, prompt text, identifiers or filesystem paths.
            row = dict(kind=kind, problems=[type(exc).__name__])
            if isinstance(exc, AssertionError):
                print(f"{kind}: {exc}", file=sys.stderr)
        failures += bool(row["problems"])
        if args.summary:
            counts[json.dumps(row, sort_keys=True)] += 1
        else:
            print(json.dumps(dict(row, repeat=i), sort_keys=True), flush=True)
    if args.summary:
        traces = [dict(json.loads(row), trials=count) for row, count in counts.items()]
        traces.sort(key=lambda t: t["kind"])
        print(json.dumps(dict(trials=len(schedule), failures=failures, traces=traces), indent=2))
    print(f"{len(schedule)} trials, {failures} unexpected results", file=sys.stderr)
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
