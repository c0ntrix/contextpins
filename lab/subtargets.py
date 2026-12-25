"""Probe selection while real Codex parent and child requests wait on loopback."""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import replace
from pathlib import Path

from contextpins.transport import Client
from lab.fixture import Fixture, Handler
from lab.runtime import wait_until
from lab.shared import shared, single_target


def require(condition, reason):
    if not condition:
        raise AssertionError(reason)


class SpawnHandler(Handler):
    def do_POST(self):
        if self.headers.get("Authorization") or self.headers.get("x-api-key"):
            self.server.errors.append("Unexpected authentication on a loopback request")
            self.send_error(403)
            return
        super().do_POST()

    def event(self, event_type, **data):
        # The regular fixture emits unqualified shell calls. Codex requires
        # this Responses field for tools advertised inside a namespace.
        if data.get("item", {}).get("name") == "spawn_agent":
            data["item"]["namespace"] = "multi_agent_v1"
        super().event(event_type, **data)


class SpawnScript:
    def __init__(self):
        self.parent = None
        self.pending = {}
        self.release_parent = threading.Event()
        self.release_child = threading.Event()

    def decide(self, request, meta):
        tools = request.get("tools", [])
        if not tools:
            return None, "Local fixture"
        require(meta.get("analytics_enabled") is False, "Expected analytics disabled")
        thread = meta["thread_id"]
        if self.parent is None:
            require(
                any(
                    t.get("name") == "multi_agent_v1"
                    and any(tool["name"] == "spawn_agent" for tool in t.get("tools", []))
                    for t in tools
                ),
                "This Codex build does not advertise multi_agent_v1.spawn_agent",
            )
            self.parent = thread
            return "spawn_agent", {"message": "Reply that the local child is ready."}
        gate = self.release_parent if thread == self.parent else self.release_child
        self.pending[thread] = meta["turn_id"]
        require(gate.wait(40), "Fixture gate timed out")
        return None, "Local task complete."


def configure(root, env):
    with (root / "codex/config.toml").open("a", encoding="utf-8") as config:
        config.write("\n[features]\nmulti_agent=true\nmulti_agent_v2=false\n")


def active(owner, pending, thread):
    info = owner.rpc("thread/read", threadId=thread, includeTurns=False)["thread"]
    require(info["id"] == thread, "Mismatched thread ID")
    require(info["cwd"] == str(owner.work), "Different project")
    require(info["status"]["type"] == "active", "Expected an active thread")
    turns = owner.rpc(
        "thread/turns/list", threadId=thread, itemsView="notLoaded", sortDirection="desc", limit=1
    )["data"]
    head = turns[0]
    require(head["status"] == "inProgress" and head["id"] == pending[thread], "Wrong live turn")
    require(head["rootTurnId"] == owner.turn, "Expected a common root turn")
    return info, head


def selectors(owner, child, turn, entry):
    root = single_target(owner)
    with Client(owner.socket) as client:
        # Keep the server's own default source filter distinct from the
        # product check. Some builds already omit child rows at this stage.
        page = client.read(
            "thread/list",
            includedThreadIds=[owner.thread, child],
            cwd=str(owner.work),
            sourceKinds=[],
            modelProviders=[],
            useStateDbOnly=True,
            limit=100,
        )
        labels = {owner.thread: "parent", child: "child"}
        listed = sorted(labels[t["id"]] for t in page["data"])
        require(client.target(owner.work, owner.thread) == root, "Root lookup failed")
        require(client.target(owner.work, child) is None, "Raw subagent ID was selectable")

    def cli(*args, expected=0):
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(entry), *args],
            cwd=owner.work,
            env=owner.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=6,
        )
        require(proc.returncode == expected, f"Unexpected {args[0]} exit code {proc.returncode}")
        return proc.stdout

    socket = ["--socket", str(owner.socket)]
    rows = json.loads(cli("targets", *socket, "--json"))
    require(
        [(r["thread"], r["turn"], r["target"]) for r in rows] == [(root.thread, root.turn, root.key)],
        "CLI did not list only the root",
    )
    # A raw ID is not a CLI selection key. Also try the key the child would
    # have if it were eligible, then verify the positive control was saved.
    candidate = replace(root, thread=child, turn=turn["id"], started=turn["startedAt"])
    for key in (child, candidate.key):
        cli("note", *socket, "--target", key, "--draft", "Child probe", expected=2)
    require(json.loads(cli("status", "--json")) == [], "Ineligible draft was created")
    cli("note", *socket, "--target", root.key, "--draft", "Root probe")
    saved = json.loads(cli("status", "--json"))
    require(
        [(r["thread"], r["turn"], r["delivery"]) for r in saved] == [(root.thread, root.turn, "draft")],
        "Expected exactly one root draft",
    )
    return listed


def trial(binary, entry):
    script = SpawnScript()
    with tempfile.TemporaryDirectory() as temp, Fixture(script) as server:
        server.RequestHandlerClass = SpawnHandler
        with shared(Path(temp).resolve(), server.url, binary, configure) as owner:
            try:
                owner.start("Spawn one local child and wait for it.")
                wait_until(
                    lambda: len(script.pending) == 2 or server.errors,
                    label="concurrent parent and child model requests",
                )
                require(not server.errors, "Could not start multi_agent_v1.spawn_agent")
                ids = owner.rpc("thread/loaded/list", limit=10)["data"]
                require(set(ids) == set(script.pending), "Wrong loaded threads")
                require(script.parent == owner.thread, "Wrong parent")
                (child,) = set(ids) - {owner.thread}
                parent, _ = active(owner, script.pending, owner.thread)
                info, turn = active(owner, script.pending, child)
                require(info["parentThreadId"] == owner.thread, "Child lacks the expected parent")
                spawn = info["source"]["subAgent"]["thread_spawn"]
                require(spawn["parent_thread_id"] == owner.thread, "Missing genuine spawn metadata")
                listed = selectors(owner, child, turn, entry)
                for thread, gate in [
                    (child, script.release_child),
                    (owner.thread, script.release_parent),
                ]:
                    gate.set()
                    done = owner.receive(lambda e: e.get("method") == "turn/completed")["params"]
                    require(done["threadId"] == thread, "Unexpected completion")
                    require(done["turn"]["status"] == "completed", "Unsuccessful completion")
                require(not server.errors and not server.closed_early, "Loopback fixture failed")
                require(owner.metrics()["turns"] == 2, "Unexpected extra turn")
            finally:
                script.release_child.set()
                script.release_parent.set()
            return dict(
                codex=owner.info["userAgent"].split("/")[1].split()[0],
                spawn="multi_agent_v1.spawn_agent",
                active_same_project=len(ids),
                direct_input=dict(
                    parent=parent["canAcceptDirectInput"], child=info["canAcceptDirectInput"]
                ),
                server_project_list=listed,
                discovered=["parent"],
                child_lookup=None,
                child_cli_rejections=["raw_id", "derived_key"],
                saved_drafts=["parent"],
                completed=2,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", default=shutil.which("codex"))
    parser.add_argument("--entry", type=Path, default=Path(__file__).resolve().parents[1] / "run")
    args = parser.parse_args()
    if not args.codex:
        parser.error("Provide --codex or install a local Codex CLI.")
    print(json.dumps(trial(args.codex, args.entry.resolve(strict=True)), sort_keys=True))


if __name__ == "__main__":
    main()
