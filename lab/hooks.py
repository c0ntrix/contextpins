"""Probe whether an acknowledged turn/steer survives a local prompt hook."""

import argparse
import json
import shlex
import shutil
import tempfile
from pathlib import Path
from uuid import uuid4

from contextpins.transport import Client
from lab.fixture import Fixture, Script
from lab.runtime import Codex, wait_until
from lab.scenarios import CASES
from lab.shared import shared, single_target

MODES = ("block", "pass", "disabled", "no_steer", "post_marker")
MARKER = "FIXED_POST_MARKER"
REASON = "FIXED_HOOK_DENIAL"


def require(condition, label):
    if not condition:
        raise AssertionError(label)


def hook_source(case, mode):
    # Only the two synthetic prompts are compared. Never echo input into context.
    return f"""
import json
import sys
from pathlib import Path

message = json.load(sys.stdin)
if message.get("hook_event_name") == "PostToolUse":
    label = "post"
elif message.get("prompt") == {case.prompt!r}:
    label = "initial"
elif message.get("prompt") == {case.note!r}:
    label = "late"
else:
    label = "other"

with Path(__file__).with_name("events").open("a") as out:
    print(label, file=out)
if label == "late" and {mode in ("block", "disabled", "no_steer")}:
    print(json.dumps(dict(decision="block", reason={REASON!r})))
elif label == "post":
    output = dict(hookEventName="PostToolUse", additionalContext={MARKER!r})
    print(json.dumps(dict(hookSpecificOutput=output)))
"""


def inventory(owner, root, command, event):
    (row,) = owner.rpc("hooks/list", cwds=[str(root / "work")])["data"]
    require(not row["errors"] and len(row["hooks"]) == 1, "Expected only the fixture hook")
    (hook,) = row["hooks"]
    require(
        hook["sourcePath"] == str(root / "codex/hooks.json")
        and hook["source"] == "user"
        and hook["eventName"] == event[0].lower() + event[1:]
        and hook["handlerType"] == "command"
        and hook["command"] == command
        and not hook["async"]
        and not hook["isManaged"],
        "Unexpected hook source, command or event",
    )
    return hook


def configure(root, env, binary, command, event, source, enabled):
    home = root / "codex"
    file = home / "decision.py"
    file.write_text(source, encoding="utf-8")
    handler = {"type": "command", "command": command, "timeout": 5}
    (home / "hooks.json").write_text(json.dumps({"hooks": {event: [{"hooks": [handler]}]}}))

    # Obtain the actual key and hash without starting a thread. Scope trust to
    # precisely the generated command, in this disposable Codex home only.
    reader = Codex(root, env, binary)
    try:
        hook = inventory(reader, root, command, event)
        require(hook["trustStatus"] == "untrusted", "Unexpected prior hook trust")
        require(file.read_text(encoding="utf-8") == source, "Hook script changed")
    finally:
        reader.close()
    with (home / "config.toml").open("a", encoding="utf-8") as config:
        print(f"\n[hooks.state.{json.dumps(hook['key'])}]", file=config)
        print(f"trusted_hash = {json.dumps(hook['currentHash'])}", file=config)
        print(f"enabled = {json.dumps(enabled)}", file=config)


class Probe(Script):
    def __init__(self, case, work):
        super().__init__(case, work)
        self.markers = []

    def decide(self, request, meta):
        if request.get("tools"):
            count = 0
            for item in request["input"]:
                text = json.dumps(item, ensure_ascii=False)
                if self.case.note in text:
                    require(item.get("role") == "user", "Late note changed role")
                if MARKER in text:
                    require(item.get("role") == "developer", "PostToolUse context changed role")
                    count += text.count(MARKER)
            self.markers.append(count)
        return super().decide(request, meta)


def trial(binary, case, mode):
    with tempfile.TemporaryDirectory(prefix="pins-hook-") as tmp:
        root = Path(tmp).resolve()
        work = root / "work"
        work.mkdir()
        case.setup(work)
        subject = work / "subject.py"
        before = subject.read_bytes()
        probe = Probe(case, work)
        log = root / "codex/events"
        event = "PostToolUse" if mode == "post_marker" else "UserPromptSubmit"
        command = "python3 -IB " + shlex.quote(str(root / "codex/decision.py"))
        enabled = mode != "disabled"

        def observed():
            return log.read_text().splitlines() if log.exists() else []

        def setup(root, env):
            configure(root, env, binary, command, event, hook_source(case, mode), enabled)

        with Fixture(probe) as server, shared(root, server.url, binary, setup) as owner:
            hook = inventory(owner, root, command, event)
            require(hook["trustStatus"] == "trusted", "Local trust missing")
            require(hook["enabled"] == enabled, "Wrong hook enablement")
            owner.start(case.prompt)
            gate = work / "progress"
            wait_until(lambda: gate.exists() and gate.read_text() == "start\n", label="live tool")

            ack = None
            if mode != "no_steer":
                target = single_target(owner)
                with Client(owner.socket) as client:
                    # Returns normally only when turnId matches the expected turn.
                    client.steer(target, str(uuid4()), case.note)
                    ack = True
            at_gate = observed()
            require(len(probe.calls) == 1 and gate.read_text() == "start\n", "Gate ended prematurely")
            (work / "release").touch()
            done = owner.receive(lambda e: e.get("method") == "turn/completed")["params"]["turn"]
            hooks = [e["params"] for e in owner.events if e.get("method") == "hook/completed"]
            require(
                not server.errors and not server.closed_early and not probe.auxiliary, "Extra activity"
            )
            require(done["id"] == owner.turn, "Unexpected turn end")
            require(
                all((h["threadId"], h["turnId"]) == (owner.thread, owner.turn) for h in hooks)
                and all((c["thread"], c["turn"]) == (owner.thread, owner.turn) for c in probe.calls),
                "Request or hook changed thread or turn",
            )
            require(all(c["goal"] for c in probe.calls), "Initial task missing")
            require(all(c["gate_result"] for c in probe.calls[1:]), "Missing gate output")
            after = subject.read_bytes()
            goal, addition = case.holdouts(after)
            return dict(
                codex=owner.info["userAgent"].split("/")[1].split()[0],
                case=case.name,
                mode=mode,
                trust=hook["trustStatus"],
                enabled=hook["enabled"],
                steer_ack=ack,
                hooks_before_release=at_gate,
                hook_inputs=observed(),
                hook_status=[h["run"]["status"] for h in hooks],
                block_feedback=any(
                    entry["kind"] == "feedback" and REASON in entry["text"]
                    for h in hooks
                    for entry in h["run"]["entries"]
                ),
                gate_finished=gate.read_text() == "start\nend\n",
                turn_status=done["status"],
                task_requests=len(probe.calls),
                note_user_copies=[c["copies"] for c in probe.calls],
                marker_developer_copies=probe.markers,
                scripted_final_messages=len(probe.final_messages),
                source_changed=after != before,
                goal=goal,
                addition=addition,
                **owner.metrics(),
            )


def check(row):
    """Fail visibly on any divergence from the recorded two-build observations."""
    mode = row["mode"]
    blocked = mode == "block"
    sent = mode != "no_steer"
    marker = mode == "post_marker"
    initial = [] if marker or mode == "disabled" else ["initial"]
    labels = ["post", "post"] if marker else initial + (["late"] if sent and initial else [])
    expected = dict(
        steer_ack=True if sent else None,
        hooks_before_release=initial,
        hook_inputs=labels,
        hook_status=["completed", "blocked"] if blocked else ["completed"] * len(labels),
        block_feedback=blocked,
        gate_finished=True,
        turn_status="completed",
        task_requests=1 if blocked else 3,
        note_user_copies=[0] if blocked else [0, int(sent), int(sent)],
        marker_developer_copies=[0, 1, 2] if marker else [0] * row["task_requests"],
        scripted_final_messages=int(not blocked),
        source_changed=not blocked,
        goal=not blocked,
        addition=sent and not blocked,
        turns=1,
        tool_exits=[0] if blocked else [0, 0],
        user_items=1 + int(sent and not blocked),
    )
    for key, value in expected.items():
        require(row[key] == value, f"{mode} / {row['case']} changed {key}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", default="codex", help="Local Codex CLI executable")
    parser.add_argument("--repeat", type=int, default=1, help="Fresh trials per task and mode")
    args = parser.parse_args()
    binary = shutil.which(args.codex)
    if not binary:
        parser.error("Provide --codex or install a local Codex CLI")
    if args.repeat < 1:
        parser.error("Use a positive repeat count")
    for case in CASES.values():
        for mode in MODES:
            runs = [trial(Path(binary).absolute(), case, mode) for _ in range(args.repeat)]
            require(all(row == runs[0] for row in runs), "Replicates disagree")
            print(json.dumps(dict(runs[0], trials=len(runs)), sort_keys=True), flush=True)
            check(runs[0])


if __name__ == "__main__":
    main()
