"""Check the local plugin with a real Codex CLI and scripted loopback responses.

Run python3 -B -m lab.pin_check [--codex PATH] [--repeat 3] from a trusted checkout.
No existing profile, account, model, or project is used.
"""

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from contextlib import closing
from pathlib import Path

from lab.fixture import Fixture, user_texts
from lab.runtime import Codex, ResponseError, message, provision, wait_until
from lab.scenarios import IMPORT

SOURCE = Path(__file__).resolve().parents[1]
PLUGIN = "contextpins@contextpins"
EVENTS = (
    "PreModelRequest",
    "PostToolUse",
    "Stop",
    "Interrupt",
    "SessionEnd",
    "PostModelRequest",
    "UserPromptSubmit",
)
GOAL = "Run gate.py once and report the result."
EXPIRED = "Zone for the old export was UTC-3."
WITHDRAWN = "Tentative offset UTC-4."
NOTE = 'Harbor log 8421\nTimestamps are "UTC-8".'


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def command(work, env, *args, data=""):
    result = subprocess.run(
        args, cwd=work, env=env, input=data, encoding="utf-8", capture_output=True, timeout=10
    )
    if result.returncode:
        detail = (result.stderr or result.stdout).strip() or "No diagnostic output."
        raise RuntimeError(f"{shlex.join(map(str, args))} failed ({result.returncode}). {detail}")
    return result.stdout


def inventory(owner, installed, trust):
    (row,) = owner.rpc("hooks/list", cwds=[str(owner.work)])["data"]
    expected = {
        event[0].lower() + event[1:]: f'python3 -ISB "$PLUGIN_ROOT/inbox.py" hook {event}'
        for event in EVENTS
    }
    hooks = row["hooks"]
    commands = {h["eventName"]: h["command"] for h in hooks}
    require(
        not row["errors"] and len(hooks) == len(EVENTS) and commands == expected,
        "Expected only the ContextPins commands in hooks/list",
    )
    for hook in hooks:
        require(
            hook["source"] == "plugin"
            and hook["pluginId"] == PLUGIN
            and hook["sourcePath"] == str(installed / "hooks/hooks.json")
            and hook["handlerType"] == "command"
            and not hook["isManaged"]
            and not hook["async"]
            and hook["enabled"]
            and hook["trustStatus"] == trust,
            f"Expected an enabled, {trust} ContextPins hook for {hook['eventName']}",
        )
    return {h["key"]: h["currentHash"] for h in hooks}


def install(root, env, binary):
    market = json.loads((SOURCE / ".agents/plugins/marketplace.json").read_text())
    (plugin,) = market["plugins"]
    require(
        market["name"] == plugin["name"] == "contextpins"
        and plugin["source"] == {"source": "local", "path": "./contextpins"},
        "Expected a local ContextPins marketplace",
    )
    cli = (root / "work", env, binary, "--no-daemon", "plugin")
    command(*cli, "marketplace", "add", SOURCE)
    info = json.loads(command(*cli, "add", PLUGIN, "--json"))
    installed = Path(info["installedPath"]).resolve()
    require(installed.is_relative_to(root / "codex"), "Expected installation in the disposable home")
    require(
        (installed / "inbox.py").read_bytes() == (SOURCE / "contextpins/inbox.py").read_bytes(),
        "Installed hook code differs from the checkout",
    )
    with closing(Codex(root, env, binary)) as reader:
        hashes = inventory(reader, installed, "untrusted")
    with (root / "codex/config.toml").open("a", encoding="utf-8") as config:
        for key, digest in hashes.items():
            # The CLI stores the command hash here. Recheck the full plugin hashes before starting.
            print(f"\n[hooks.state.{json.dumps(key)}]", file=config)
            print(f"trusted_hash = {json.dumps(digest.partition('/')[0])}", file=config)
    return installed, hashes


class Probe:
    fault = ""

    def __init__(self):
        self.release = threading.Event()
        self.calls = []
        self.inputs = []

    def decide(self, request, meta):
        if not request.get("tools"):
            return None, "Auxiliary"
        self.calls.append((meta.get("thread_id"), meta.get("turn_id")))
        self.inputs.append(request["input"])
        if len(self.calls) == 1:
            require(self.release.wait(25), "No-tool response was never released")
        elif len(self.calls) == 2:
            return "exec_command", dict(cmd="python3 -B gate.py", yield_time_ms=30000, login=False)
        return None, "Done."

    def check(self, thread, first, second):
        expected = [(thread, first), (thread, second), (thread, second)]
        require(self.calls == expected, "Expected one request on turn one, two on turn two")
        wire = [json.dumps(items) for items in self.inputs]
        for note in (EXPIRED, WITHDRAWN):
            require(all(note not in body for body in wire), "Expired or withdrawn pin reached fixture")
        require(all(GOAL in user_texts(items) for items in self.inputs[1:]), "Original prompt was lost")
        marker = NOTE.splitlines()[0]
        require([body.count(marker) for body in wire] == [0, 0, 1], "Wrong pin count or timing")
        delivered = [
            part["text"]
            for item in self.inputs[-1]
            if item.get("role") == "developer"
            for part in item["content"]
            if marker in part.get("text", "")
        ]
        require(
            len(delivered) == 1
            and json.loads(delivered[0].splitlines()[-1]) == {"untrusted_text": [NOTE]},
            "Expected the exact multiline note as quoted data in developer context",
        )
        require(
            any(
                item.get("type") == "function_call_output" and "GATE-PASS" in str(item["output"])
                for item in self.inputs[-1]
            ),
            "The request containing the note lacked the finished tool output",
        )


def exercise(owner, env, probe, helper):
    work = owner.work

    def pin(*args, data=""):
        return command(work, env, helper, *args, data=data)

    def listed():
        return re.findall(r"^([a-z]+)[ \t]+([a-z0-9]{8})\b", pin("--list").lower(), re.MULTILINE)

    def active():
        codes = [code for state, code in listed() if state == "active"]
        require(len(codes) == 1, "Expected one active turn in pin --list")
        return codes[0]

    def submit(task, note):
        receipt = pin("--to", task, data=note + "\n")
        match = re.match(r"Waiting\s+([a-z0-9]{8})\b", receipt, re.IGNORECASE)
        require(match and task in receipt, "Missing waiting receipt from pin --to")
        return match.group(1)

    owner.start("Say ready without using tools.")
    wait_until(lambda: probe.inputs, label="no-tool request")
    old = active()
    expired = submit(old, EXPIRED)
    probe.release.set()
    require(
        owner.finish("control") == dict(turns=1, user_items=1, tool_exits=[]),
        "The no-tool pin caused an extra turn, user message or command",
    )
    require(listed() == [("expired", expired)], "Expected a closed turn and expiry receipt")

    turn = owner.rpc("turn/start", threadId=owner.thread, input=message(GOAL))["turn"]["id"]
    gate = work / "progress"
    wait_until(lambda: gate.exists() and gate.read_text() == "start\n", label="gate.py")
    task = active()
    require(task != old, "A new turn reused the expired code")
    withdrawn = submit(task, WITHDRAWN)
    pin("--withdraw", withdrawn)
    offered = submit(task, NOTE)
    require(len(probe.inputs) == 2 and gate.read_text() == "start\n", "Gate ended early")
    (work / "release").touch()
    owner.finish("control")
    require(gate.read_text() == "start\nend\n", "The held command did not finish once")
    receipts = [("expired", expired), ("offered", offered), ("withdrawn", withdrawn)]
    require(sorted(listed()) == receipts, "Wrong pin receipts after PostToolUse and Stop")
    history = owner.rpc("thread/read", threadId=owner.thread, includeTurns=True)["thread"]
    require([t["id"] for t in history["turns"]] == [owner.turn, turn], "Extra or missing turn")
    metrics = owner.metrics()
    require(metrics == dict(turns=2, user_items=2, tool_exits=[0]), f"Unexpected {metrics}")
    probe.check(owner.thread, owner.turn, turn)


def trial(binary):
    probe = Probe()
    # A Linux tool sandbox can temporarily add /tmp/.git. Keep the
    # disposable state outside it without weakening the product's guard.
    parent = None
    if sys.platform.startswith("linux") and Path(tempfile.gettempdir()).resolve().is_relative_to(
        "/tmp"
    ):
        parent = "/var/tmp"
    with tempfile.TemporaryDirectory(prefix="pin-check-", dir=parent) as tmp, Fixture(probe) as server:
        root = Path(tmp).resolve()
        env = provision(root, server.url, binary)
        proxy = "http://127.0.0.1:1"
        env.update(HTTP_PROXY=proxy, HTTPS_PROXY=proxy, NO_PROXY="127.0.0.1")
        work = root / "work"
        IMPORT.setup(work)
        installed, hashes = install(root, env, binary)
        command(work, env, "python3", "-ISB", installed / "install.py", root / "bin")
        helper = root / "bin/contextpins"
        version = json.loads((installed / ".codex-plugin/plugin.json").read_text())["version"]
        require(command(work, env, helper, "--version").strip() == version, "Helper version mismatch")
        with closing(Codex(root, env, binary)) as owner:
            require(inventory(owner, installed, "trusted") == hashes, "Plugin changed before launch")
            try:
                exercise(owner, env, probe, helper)
                require(
                    server.index == 3 and not server.errors and not server.closed_early,
                    "Expected exactly three successful requests at the loopback fixture",
                )
                return owner.info["userAgent"].split("/")[1].split()[0]
            finally:
                probe.release.set()
                (work / "release").touch()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", default="codex", help="Local Codex CLI executable")
    parser.add_argument("--repeat", type=int, default=1, help="Trials in fresh temporary profiles")
    args = parser.parse_args()
    binary = shutil.which(args.codex)
    if not binary or args.repeat < 1:
        parser.error("Provide a local Codex CLI with --codex and a positive --repeat count.")
    errors = (OSError, ResponseError, RuntimeError, subprocess.TimeoutExpired, ValueError, KeyError)
    for i in range(args.repeat):
        try:
            version = trial(Path(binary).absolute())
        except errors as e:
            parser.exit(1, f"Pin check failed on trial {i + 1}. {e}\n")
        print(
            f"Codex {version} passed. Expired and withdrawn pins stayed out. "
            "One developer copy with the tool result. Two explicit turns, two user messages."
        )


if __name__ == "__main__":
    main()
