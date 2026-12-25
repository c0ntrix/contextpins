"""Measure delivery and replay of one user message in a private synthetic thread.

Run python3 -B -m lab.injection --repeat 3 from the checkout. The fixture
sends only local canned responses. Keep identifiers and message bodies in memory.
"""

import argparse
import json
import random
import shutil
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

from lab.compaction import SETTLE, require, terminal
from lab.fixture import Fixture, count_note
from lab.runtime import ResponseError, message, wait_until
from lab.scenarios import TREE
from lab.shared import shared

# One inline 1x1 PNG. No file service, network URL or remote image model.
PNG = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lE"
    "QVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def configure(root, env):
    env.update(
        HTTP_PROXY="http://127.0.0.1:1",
        HTTPS_PROXY="http://127.0.0.1:1",
        NO_PROXY="localhost,127.0.0.1",
    )


class Probe:
    fault = ""

    def __init__(self, active):
        self.active = active
        self.calls = []
        self.left = f"Überblick\n{uuid4()}"
        self.right = f"{uuid4()}\n後続 📌"
        self.uid = str(uuid4())

    def submit(self, owner, method):
        thread = owner.thread
        try:
            if method == "steer":
                reply = owner.rpc(
                    "turn/steer",
                    threadId=thread,
                    expectedTurnId=owner.turn,
                    clientUserMessageId=self.uid,
                    input=message(self.left) + [dict(type="image", url=PNG)] + message(self.right),
                )
                require(reply.get("turnId") == owner.turn, "unconfirmed turn")
            else:
                content = [
                    dict(type="input_text", text=self.left),
                    dict(type="input_image", image_url=PNG),
                    dict(type="input_text", text=self.right),
                ]
                reply = owner.rpc(
                    "thread/inject_items",
                    threadId=thread,
                    items=[dict(type="message", role="user", content=content)],
                )
                require(reply == {}, "unexpected injection reply")
            return 0
        except ResponseError:
            code = owner.events[-1]["error"]["code"]
            require(type(code) is int, "invalid error")
            return code

    def count(self, items):
        """Count each exact string, images, byte-identical images and ordered triples."""
        left = images = right = identical = ordered = 0
        for item in items:
            if item.get("type") != "userMessage" and item.get("role") != "user":
                continue
            order = []
            for part in item.get("content", []):
                if part.get("type") in ("text", "input_text"):
                    text = part["text"]
                    left += text.count(self.left)
                    right += text.count(self.right)
                    if self.left in text:
                        order.append(1)
                    if self.right in text:
                        order.append(3)
                elif part.get("type") in ("image", "input_image"):
                    images += 1
                    identical += part.get("url", part.get("image_url")) == PNG
                    order.append(2)
            ordered += order == [1, 2, 3]
        require(left == images == right == identical == ordered, "partial or reordered payload")
        return ordered

    def decide(self, request, meta):
        require("compaction" not in meta, "unexpected compaction")
        inputs = request["input"]
        self.calls.append(
            (meta["thread_id"], meta["turn_id"], self.count(inputs), count_note(inputs, TREE.task))
        )
        if self.active and len(self.calls) == 1:
            tools = {t.get("name") for t in request["tools"]}
            require("exec_command" in tools, "missing local tool")
            return "exec_command", dict(cmd="python3 -B gate.py", yield_time_ms=30000, login=False)
        if self.active and len(self.calls) == 2:
            require(
                any("GATE-PASS" in str(i.get("output", "")) for i in inputs),
                "continuation missing tool result",
            )
        return None, "Finished."

    def visible(self, items):
        users = [i for i in items if i["type"] == "userMessage"]
        tagged = [i for i in users if i.get("clientId") == self.uid]
        require(self.count(tagged) == len(tagged), "client ID attached to wrong item")
        return dict(users=len(users), tagged=len(tagged), copies=self.count(users))

    def history(self, turns):
        items = [i for t in turns for i in t["items"]]
        return dict(turns=len(turns), **self.visible(items))


def inspect(owner):
    thread = owner.rpc("thread/read", threadId=owner.thread, includeTurns=True)["thread"]
    require(thread["id"] == owner.thread, "incorrect thread")
    return thread


def trial(root, binary, server, method):
    probe = server.script
    with shared(root, server.url, binary, configure) as owner:
        version = owner.info["userAgent"].split("/")[1].split()[0]
        TREE.setup(owner.work)
        owner.start(TREE.task)
        if probe.active:
            progress = owner.work / "progress"
            wait_until(lambda: progress.exists() and progress.read_text() == "start\n")
        else:
            require(terminal(owner)["status"] == "completed", "seed failed")
            time.sleep(SETTLE)
        state = inspect(owner)["status"]["type"]
        require(state == ("active" if probe.active else "idle"), "unexpected target state")
        require(len(probe.calls) == 1, "premature continuation")
        error = probe.submit(owner, method)
        if probe.active:
            require(progress.read_text() == "start\n", "gate did not hold")
            (owner.work / "release").touch()
            require(terminal(owner)["status"] == "completed", "seed failed")
            require(progress.read_text() == "start\nend\n", "tool interrupted")
            require(owner.metrics()["tool_exits"] == [0], "tool exit")
        time.sleep(SETTLE)
        saved = probe.history(inspect(owner)["turns"])
        items = [e["params"]["item"] for e in owner.events if e.get("method") == "item/completed"]
        events = probe.visible(items)
        before = len(probe.calls)
        require(all(c[:2] == (owner.thread, owner.turn) for c in probe.calls), "extra turn")
        require(all(c[3] == 1 for c in probe.calls), "original task missing")

    with shared(root, server.url, binary, configure) as fresh:
        fresh.thread = owner.thread
        resumed = fresh.rpc(
            "thread/resume",
            threadId=fresh.thread,
            cwd=str(fresh.work),
            model="gpt-5.4",
            modelProvider="fixture",
            approvalPolicy="never",
            sandbox="workspace-write",
        )["thread"]
        require(resumed["id"] == owner.thread, "resume target")
        require(resumed["turns"][0]["id"] == owner.turn, "resume turn")
        restored = probe.history(resumed["turns"])
        time.sleep(SETTLE)
        quiet = len(probe.calls) == before
        fresh.turn = fresh.rpc(
            "turn/start", threadId=fresh.thread, input=message("Continue the synthetic task.")
        )["turn"]["id"]
        require(terminal(fresh)["status"] == "completed", "follow-up failed")
        after = probe.history(inspect(fresh)["turns"])
        require(len(probe.calls) == before + 1, "extra request after resume")
        require(probe.calls[-1][:2] == (owner.thread, fresh.turn), "wrong follow-up")
        require(probe.calls[-1][3] == 1, "original task missing on resume")
        fresh.start("Separate local control.")
        require(fresh.thread != owner.thread, "expected new thread")
        require(terminal(fresh)["status"] == "completed", "control failed")
        require(len(probe.calls) == before + 2, "extra request in new thread")
        require(probe.calls[-1][:2] == (fresh.thread, fresh.turn), "wrong control")
        require(probe.calls[-1][3] == 0, "original task leaked")
    require(not server.errors and not server.closed_early, "fixture fault")
    return dict(
        codex=version,
        method=method,
        state=state,
        error=error,
        requests=[c[2] for c in probe.calls[:before]],
        events=events,
        saved=saved,
        resumed=restored,
        quiet=int(quiet),
        explicit=probe.calls[-2][2],
        after=after,
        other=probe.calls[-1][2],
    )


def check(row):
    """Regression expectations for the two measured builds."""
    active = row["state"] == "active"
    steer = row["method"] == "steer"
    accepted = int(active or not steer)
    visible = int(active and steer)
    events = dict(users=1 + visible, tagged=visible, copies=visible)
    history = dict(turns=1, **events)
    expected = dict(
        error=0 if accepted else -32600,
        requests=[0, 1] if active else [0],
        events=events,
        saved=history,
        resumed=history,
        quiet=1,
        explicit=accepted,
        after=dict(turns=2, users=2 + visible, tagged=visible, copies=visible),
        other=0,
    )
    return [key for key, value in expected.items() if row[key] != value]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", default=shutil.which("codex"))
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    if args.repeat < 1 or not args.codex:
        parser.error("Use a positive repeat count and an installed Codex CLI.")
    binary = str(Path(args.codex).resolve())
    schedule = [(m, a) for m in ("inject", "steer") for a in (True, False)] * args.repeat
    random.Random(603).shuffle(schedule)
    counts = Counter()
    failures = 0
    for method, active in schedule:
        try:
            with tempfile.TemporaryDirectory(prefix="ip-") as tmp, Fixture(Probe(active)) as server:
                row = trial(Path(tmp).resolve(), binary, server, method)
                row["problems"] = check(row)
        except Exception as exc:
            row = dict(method=method, active=active, problems=[type(exc).__name__])
        failures += bool(row["problems"])
        counts[json.dumps(row, sort_keys=True)] += 1
    traces = [dict(json.loads(row), trials=count) for row, count in counts.items()]
    traces.sort(key=lambda t: (t["method"], t.get("state", "")))
    print(json.dumps(dict(trials=len(schedule), failures=failures, traces=traces), indent=2))
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
