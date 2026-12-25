"""Isolated test runtimes, with a different process, HOME and project in every trial."""

import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


def _tool_path(root, codex):
    # Use the same Python as the demo and allow npm's env-node launcher.
    # Never prepend the caller's entire bin directory to the test shell.
    if os.pathsep in str(root):
        raise ValueError("Choose a temporary directory without a colon.")
    node = None
    if codex:
        with open(codex, "rb") as launcher:
            first = launcher.readline(128).split()
        if first[:2] == [b"#!/usr/bin/env", b"node"] or first[:3] == [
            b"#!/usr/bin/env",
            b"-S",
            b"node",
        ]:
            dirs = (p for p in os.get_exec_path() if os.path.isabs(p))
            node = shutil.which("node", path=os.pathsep.join(dirs))
            if not node:
                raise RuntimeError("The npm Codex launcher requires Node.js on an absolute PATH.")
    # A restart shares the trial's history, but must never reuse executables
    # left on PATH by the first process. The trial owns and removes both dirs.
    tools = Path(tempfile.mkdtemp(prefix="interpreters-", dir=root))
    (tools / "python3").symlink_to(sys.executable)
    if node:
        (tools / "node").symlink_to(node)
    return os.pathsep.join([str(tools), "/usr/bin", "/bin", "/usr/sbin", "/sbin"])


def provision(root, url, codex=None):
    if root.is_symlink():
        raise ValueError("The trial root must not be a symlink.")
    for name in ("work", "home", "codex", "tmp"):
        directory = root / name
        if directory.is_symlink():
            raise ValueError(f"The trial's {name} directory must not be a symlink.")
        directory.mkdir(mode=0o700, exist_ok=True)
    env = dict(
        HOME=str(root / "home"),
        CODEX_HOME=str(root / "codex"),
        TMPDIR=str(root / "tmp"),
        PATH=_tool_path(root, codex),
        LANG="en_US.UTF-8",
        SHELL="/bin/sh",
        RUST_LOG="error",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
    )
    config = root / "codex/config.toml"
    # Replace the directory entry without writing through an old link.
    with tempfile.NamedTemporaryFile("w", dir=config.parent, encoding="utf-8", delete=False) as out:
        out.write(
            f"""
cli_auth_credentials_store="file"
model="gpt-5.4"
model_provider="fixture"
check_for_update_on_startup=false
web_search="disabled"
[analytics]
enabled=false
[feedback]
enabled=false
[model_providers.fixture]
name="Loopback fixture"
base_url="{url}"
wire_api="responses"
requires_openai_auth=false
request_max_retries=0
stream_max_retries=0
[projects.{json.dumps(str(root / "work"))}]
trust_level="trusted"
"""
        )
    os.replace(out.name, config)
    return env


def message(text):
    return [dict(type="text", text=text, text_elements=[])]


def wait_until(check, timeout=12, label="condition"):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.005)
    raise TimeoutError(f"Timed out waiting for {label}")


class ResponseError(Exception):
    pass


class Lines:
    def __init__(self, cmd, work, env):
        self.events = []
        self.pending = queue.Queue()
        self.counter = 0
        self.process = subprocess.Popen(
            cmd,
            cwd=work,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )
        self.err = []
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.stderr = threading.Thread(target=lambda: self.err.extend(self.process.stderr), daemon=True)
        self.reader.start()
        self.stderr.start()

    def _read(self):
        for line in self.process.stdout:
            self.pending.put(json.loads(line))
        self.pending.put(None)

    def write(self, obj):
        self.process.stdin.write(json.dumps(obj) + "\n")
        self.process.stdin.flush()

    def receive(self, predicate, timeout=15):
        end = time.monotonic() + timeout
        while True:
            try:
                item = self.pending.get(timeout=max(0, end - time.monotonic()))
            except queue.Empty:
                raise TimeoutError(
                    "No matching runtime event. " + "".join(self.err[-3:])[-500:]
                ) from None
            if item is None:
                raise RuntimeError("Runtime exited. " + "".join(self.err[-3:])[-500:])
            self.events.append(item)
            if predicate(item):
                return item

    def rpc(self, method, **params):
        self.counter += 1
        self.write(dict(id=self.counter, method=method, params=params))
        result = self.receive(lambda d: d.get("id") == self.counter)
        if "error" in result:
            raise ResponseError(str(result["error"]))
        return result["result"]

    def close(self):
        p = self.process
        try:
            p.stdin.close()
        except BrokenPipeError:
            pass
        try:
            p.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            p.terminate()
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self.reader.join(2)
        self.stderr.join(2)
        p.stdout.close()
        p.stderr.close()


class Codex(Lines):
    def __init__(self, root, env, binary):
        work = root / "work"
        self.work = work
        super().__init__([binary, "--no-daemon", "app-server"], work, env)
        self.initialize()

    def initialize(self):
        self.info = self.rpc(
            "initialize",
            clientInfo=dict(name="transport_lab", version="1.0"),
            capabilities={"experimentalApi": True},
        )
        self.write(dict(method="initialized", params={}))

    def start(self, prompt):
        self.thread = self.rpc(
            "thread/start",
            cwd=str(self.work),
            approvalPolicy="never",
            sandbox="workspace-write",
            model="gpt-5.4",
            modelProvider="fixture",
            ephemeral=False,
        )["thread"]["id"]
        self.turn = self.rpc("turn/start", threadId=self.thread, input=message(prompt))["turn"]["id"]

    def send(self, kind, value):
        args = dict(threadId=self.thread, input=message(value), clientUserMessageId=str(uuid4()))
        if kind == "queue":
            return "queuedSubmission" in self.rpc("thread/queue/add", **args)
        if kind == "inject":
            return (
                self.rpc(
                    "thread/inject_items",
                    threadId=self.thread,
                    items=[
                        dict(type="message", role="user", content=[dict(type="input_text", text=value)])
                    ],
                )
                == {}
            )
        return self.rpc("turn/steer", expectedTurnId=self.turn, **args).get("turnId") == self.turn

    def finish(self, kind):
        count = 2 if kind == "queue" else 1
        for _ in range(count):
            done = self.receive(lambda d: d.get("method") == "turn/completed")["params"]["turn"]
            if done["status"] != "completed":
                raise RuntimeError(f"Unexpected turn status {done['status']}")
        return self.metrics()

    def metrics(self):
        items = [e["params"]["item"] for e in self.events if e.get("method") == "item/completed"]
        return dict(
            turns=sum(e.get("method") == "turn/started" for e in self.events),
            tool_exits=[i.get("exitCode") for i in items if i["type"] == "commandExecution"],
            user_items=sum(i["type"] == "userMessage" for i in items),
        )


class Pi(Lines):
    thread = turn = None

    def __init__(self, root, env, bundle):
        node = shutil.which("node")
        if not node:
            raise RuntimeError("The optional Pi comparison requires Node.js.")
        home = root / "home"
        env.update(
            PATH=str(Path(node).parent) + ":" + env["PATH"],
            PI_OFFLINE="1",
            PI_CODING_AGENT_DIR=str(home),
            SHELL="/bin/bash",
        )
        url = next(
            s.split('"')[1]
            for s in (root / "codex/config.toml").read_text().splitlines()
            if s.startswith("base_url=")
        )
        provider = dict(
            baseUrl=url, api="openai-responses", apiKey="synthetic", models=[dict(id="fixture")]
        )
        (home / "models.json").write_text(json.dumps({"providers": {"fixture": provider}}))
        super().__init__(
            [
                node,
                str(Path(bundle).resolve()),
                "--offline",
                "--mode",
                "rpc",
                "--no-session",
                "--no-approve",
                "--no-extensions",
                "--no-mcp",
                "--no-skills",
                "--no-context-files",
                "--no-prompt-templates",
                "--tools",
                "bash",
                "--provider",
                "fixture",
                "--model",
                "fixture",
            ],
            root / "work",
            env,
        )

    def start(self, prompt):
        self.write(dict(id="a", type="prompt", message=prompt))

    def send(self, kind, value):
        self.write(dict(id="b", type="follow_up" if kind == "pi-follow" else "steer", message=value))
        return self.receive(lambda r: r["type"] == "response" and r.get("id") == "b").get(
            "success", False
        )

    def finish(self, kind):
        self.receive(lambda r: r["type"] == "agent_settled")
        return dict(
            turns=sum(e["type"] == "agent_start" for e in self.events),
            pi_responses=sum(e["type"] == "turn_start" for e in self.events),
            tool_exits=[
                int(bool(i.get("isError"))) for i in self.events if i["type"] == "tool_execution_end"
            ],
            user_items=sum(
                e["type"] == "message_end" and e["message"]["role"] == "user" for e in self.events
            ),
        )


@contextmanager
def runtime(root, server, kind, codex=None, pi=None):
    binary = None if kind.startswith("pi-") else codex or shutil.which("codex")
    env = provision(root, server.url, binary)
    if kind.startswith("pi-"):
        agent = Pi(root, env, pi)
    else:
        agent = Codex(root, env, binary)
    try:
        yield agent
    finally:
        (root / "work/release").touch()
        agent.close()
