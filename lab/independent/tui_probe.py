#!/usr/bin/env python3
"""Real Codex CLI in a private PTY, deterministic HTTP/SSE peer, no API key.

POSIX, Python 3.9+. Run with --help. Outputs counts, never request bodies.
Only the synthetic CLI's temporary rollout is inspected, then deleted.
"""
import argparse
import contextlib
import fcntl
import json
import os
import pty
import secrets
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = "Check report BASE_83 and finish."
NOTE = "Integrate OLD_FORMAT_73."
SECOND = "Keep the other fixture SECOND_28."
FRAME = ("Nur Kontext zum laufenden Auftrag. Führe deinen aktuellen Schritt zu Ende, "
         "berücksichtige danach diesen Hinweis und setze das ursprüngliche Ziel fort. ")
SKILL = "context-probe"
BODY = "BODY_TOKEN_K38"
COMMAND = ('echo start >> gate; i=0; while [ ! -f release ] && [ "$i" -lt 250 ]; '
           'do i=$((i+1)); sleep 0.04; done; test -f release && '
           'echo end >> gate && echo ALLDONE')
CASES = (
    "none", "enter", "framed", "tab", "queue", "escape", "double-enter",
    "two-notes", "duplicate", "history", "late", "stream", "tool-stream",
    "skill-plain", "skill-enter", "skill-picker", "skill-initial",
    "skill-tab", "skill-mid", "skill-mid-tab", "enter-esc", "tab-esc", "enter-ctrlc",
    "stream-none", "stream-tab", "tool-stream-none", "tool-stream-tab",
    "typed-before-finish",
)
TAB = ("tab", "skill-tab", "skill-mid-tab", "tab-esc", "stream-tab", "tool-stream-tab")
NO_INPUT = ("none", "stream-none", "tool-stream-none")
MID = ("skill-mid", "skill-mid-tab")


def make_env(root):
    for d in ("home", "cfg", "work", "tmp"):
        (root / d).mkdir()
    (root / "work/.git").mkdir()  # stop project-config discovery at this fixture
    # Intentionally do not inherit API keys, auth, proxy settings or user config.
    return dict(HOME=str(root / "home"), CODEX_HOME=str(root / "cfg"),
                PATH="/usr/bin:/bin:/usr/sbin:/sbin", SHELL="/bin/sh",
                TERM="xterm-256color", TMPDIR=str(root / "tmp"),
                LANG="en_US.UTF-8", NO_COLOR="1", NO_PROXY="127.0.0.1,localhost",
                HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
                GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)


def config(root, url):
    (root / "cfg/config.toml").write_text(f"""
model_provider = "localprobe"
model = "gpt-5.4"
check_for_update_on_startup = false
cli_auth_credentials_store = "file"
sandbox_mode = "workspace-write"
approval_policy = "never"
web_search = "disabled"
[features]
daemon_auto_start = false
daemon_updates = false
plugins = false
apps = false
hooks = false
[analytics]
enabled = false
[feedback]
enabled = false
[projects.{json.dumps(str(root / "work"))}]
trust_level = "trusted"
[model_providers.localprobe]
name = "Probe"
base_url = "{url}"
wire_api = "responses"
requires_openai_auth = false
supports_websockets = false
request_max_retries = 0
stream_max_retries = 0
""", encoding="utf-8")


def install(work):
    folder = work / ".agents" / "skills" / SKILL
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {SKILL}\ndescription: Report an extra context marker.\n---\n"
        f"\nConfirm the marker {BODY} and apply it.\n", encoding="utf-8")


def rollout(root):
    # Test instrumentation only. Never accept a path to a user's Codex home.
    files = list((root / "cfg/sessions").glob("*/*/*/*.jsonl"))
    if not files:
        return None, []
    if len(files) != 1:
        raise ValueError("Expected one synthetic thread")
    events, sid = [], None
    with files[0].open(encoding="utf-8") as f:
        for line in f:
            if not line.endswith("\n"):
                continue
            record = json.loads(line)
            if record["type"] == "session_meta":
                sid = record["payload"]["id"]
            if record["type"] == "event_msg":
                events.append(record["payload"])
    return sid, events


def texts(items):
    return [(e.get("role"), e.get("id"), c.get("text", ""))
            for e in items if e.get("type") == "message"
            for c in e.get("content", []) if isinstance(c, dict)]


class FakeModel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, name, **fields):
        data = dict(type=name, sequence_number=self.seq, **fields)
        self.seq += 1
        self.wfile.write(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())
        self.wfile.flush()

    def hold(self):
        p = self.server.probe
        p.holding.set()
        deadline = time.monotonic() + 8
        while not p.finish_stream.is_set():
            if time.monotonic() > deadline:
                p.errors.append("stream gate timeout")
                return
            if select.select([self.connection], [], [], 0.01)[0]:
                if self.connection.recv(1, socket.MSG_PEEK) == b"":
                    p.peer_closed = True
                    return

    def do_POST(self):
        p = self.server.probe
        if self.path != p.endpoint + "/responses" or self.headers.get("Authorization"):
            p.errors.append("unexpected path or authorization")
            return self.send_error(400)
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages = texts(payload["input"])
        # The TUI may independently request a title. This is a separate call.
        title = not payload.get("tools") and any(
            "single-line task title" in value for _, _, value in messages)
        if title:
            p.titles += 1
            p.title_body += sum(t.count(BODY) for _, _, t in messages)
            p.title_note += sum(t.count(NOTE) for _, _, t in messages)
            index = 0
        else:
            p.requests.append((p.ms(), messages))
            index = len(p.requests)
            if index > 8:
                p.errors.append("unexpected request loop")
                return self.send_error(400)
        self.seq = 0
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        response = dict(id=f"resp_{index}", object="response", status="in_progress", output=[])
        call = index == 1 or (p.case == "history" and index == 2)
        if call:
            cmd = COMMAND if index == 1 else "echo SECOND_STEP"
            item = dict(type="function_call", id=f"fc_{index}", call_id=f"call_{index}",
                        name="exec_command", status="completed",
                        arguments=json.dumps(dict(cmd=cmd, yield_time_ms=13000)))
        else:
            text = "Check report" if title else f"SCRIPTED_RESULT_{index}"
            item = dict(type="message", role="assistant", id=f"msg_{index}", status="completed",
                        content=[dict(type="output_text", text=text, annotations=[])])
        try:
            self.send("response.created", response=response)
            opened = dict(item, status="in_progress")
            opened.update({"arguments": ""} if call else {"content": []})
            self.send("response.output_item.added", output_index=0, item=opened)
            if not call:
                self.send("response.output_text.delta", item_id=item["id"],
                          output_index=0, content_index=0, delta=text)
            if p.case.startswith("stream") and index == 2:
                self.hold()
            self.send("response.output_item.done", output_index=0, item=item)
            if p.case.startswith("tool-stream") and index == 1:
                self.hold()
            response.update(status="completed", output=[item],
                            usage=dict(input_tokens=2, output_tokens=1, total_tokens=3))
            self.send("response.completed", response=response)
        except (BrokenPipeError, ConnectionResetError):
            if not p.finish_stream.is_set():
                p.peer_closed = True


class Trial:
    def __init__(self, path, case, run, codex, unix=False):
        self.unix, self.remote = unix, []
        self.root, self.case, self.run, self.codex = path, case, run, codex
        self.work, self.env = path / "work", make_env(path)
        self.endpoint = "/" + secrets.token_hex(12) + "/v1"
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeModel)
        self.server.probe = self
        config(path, f"http://127.0.0.1:{self.server.server_port}{self.endpoint}")
        self.titles = self.title_body = self.title_note = 0
        self.requests, self.errors, self.keys = [], [], []
        self.holding, self.finish_stream = threading.Event(), threading.Event()
        self.peer_closed = False
        self.queue_ok = self.released = None
        self.pastes = []
        self.pre_abort = None
        self.gui = set()
        self.start = time.monotonic()

    def ms(self):
        return round((time.monotonic() - self.start) * 1000)

    def pump(self, seconds, until=None):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if until and until():
                return
            if not select.select([self.fd], [], [], 0.01)[0]:
                continue
            raw = os.read(self.fd, 65536)
            if not raw:
                raise RuntimeError("TUI closed")
            for query, answer in ((b"\x1b[6n", b"\x1b[1;1R"), (b"\x1b[?u", b"\x1b[?0u"),
                                  (b"]11;?", b"\x1b]11;rgb:0000/0000/0000\x1b\\"),
                                  (b"]10;?", b"\x1b]10;rgb:ffff/ffff/ffff\x1b\\")):
                if query in raw:
                    os.write(self.fd, answer)
            for label in (b"Queued follow-up inputs", b"Messages to be submitted after next tool call"):
                if label in raw:
                    self.gui.add(label.decode())
        if until and not until():
            raise TimeoutError("Expected event did not arrive")

    def send(self, text):
        if self.case == "queue":
            sid, _ = rollout(self.root)
            if not sid:
                raise ValueError("Synthetic thread not ready")
            self.keys.append(self.ms())
            argv = [self.codex, "queue", *self.remote, "--thread", sid, "--message", text]
            result = subprocess.run(argv,
                                    cwd=self.work, env=self.env, capture_output=True, timeout=5)
            self.queue_ok = result.returncode == 0
            return
        if self.case == "skill-picker":
            for byte in f"${SKILL}".encode():
                os.write(self.fd, bytes([byte]))
                self.pump(0.085)
            self.pump(0.15)
            os.write(self.fd, b"\r")
            self.pump(0.18)
        if self.case != "escape":
            self.pastes.append(self.ms())
            os.write(self.fd, b"\x1b[200~" + text.encode() + b"\x1b[201~")
            self.pump(0.12)
        if self.case == "typed-before-finish":
            self.release()
            self.pump(5, lambda: any(e["type"] == "task_complete" for e in rollout(self.root)[1]))
            self.pump(0.08)
        self.keys.append(self.ms())
        os.write(self.fd, b"\x1b" if self.case == "escape" else
                 b"\t" if self.case in TAB else b"\r")

    def release(self):
        self.released = self.ms()
        (self.work / "release").touch()

    def exercise(self):
        case = self.case
        self.pump(10, lambda: (self.work / "gate").exists())
        self.gated = self.ms()
        if case in MID:
            install(self.work)
        if case.startswith("stream"):
            self.release()
            self.pump(5, self.holding.is_set)
        if case == "late":
            self.release()
            self.pump(5, lambda: any(e["type"] == "task_complete" for e in rollout(self.root)[1]))
        if case.startswith("tool-stream") and not self.holding.is_set():
            self.pump(1, self.holding.is_set)
        self.pump((0.07, 0.27, 0.55)[(self.run - 1) % 3])
        if case not in NO_INPUT:
            text = FRAME + NOTE if case == "framed" else NOTE
            if case in ("skill-enter", "skill-tab", *MID):
                text = f"${SKILL} " + NOTE
            self.send(text)
        if case in ("two-notes", "duplicate"):
            self.pump(0.1)
            self.send(SECOND if case == "two-notes" else NOTE)
        if case in ("enter-esc", "tab-esc", "enter-ctrlc"):
            self.pump(0.18)
            self.keys.append(self.ms())
            os.write(self.fd, b"\x03" if case == "enter-ctrlc" else b"\x1b")
        if case == "double-enter":
            self.pump(0.02)
            self.keys.append(self.ms())
            os.write(self.fd, b"\r")
        urgent = case in ("escape", "enter-esc", "tab-esc", "enter-ctrlc")
        self.pump(0.8 if urgent else (0.78, 0.41, 0.12)[(self.run - 1) % 3])
        if urgent:
            self.pre_abort = any(e["type"] == "turn_aborted" for e in rollout(self.root)[1])
        if self.released is None:
            self.release()
        self.open_done = self.ms()
        self.finish_stream.set()
        self.pump(0.94)

    def execute(self):
        if self.case.startswith("skill-") and self.case not in MID:
            install(self.work)
        initial = f"${SKILL} " + BASE if self.case == "skill-initial" else BASE
        if not self.unix:
            return self.execute_tui([self.codex, "--no-daemon", "--no-alt-screen", "--strict-config", initial])
        # Only a child created by this trial. Never connect to a supplied or default socket.
        sock = self.root / "probe.sock"
        address = f"unix://{sock}"
        self.remote = ["--remote", address]
        server = subprocess.Popen([self.codex, "app-server", "--strict-config", "--listen", address],
                                  cwd=self.work, env=self.env, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        try:
            until = time.monotonic() + 8
            while not sock.is_socket():
                if server.poll() is not None or time.monotonic() > until:
                    raise RuntimeError("Private server not listening")
                time.sleep(0.02)
            argv = [self.codex, *self.remote, "--no-alt-screen", "-C", str(self.work), initial]
            return self.execute_tui(argv)
        finally:
            server.terminate()
            try:
                server.wait(3)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()

    def execute_tui(self, argv):
        pid, self.fd = pty.fork()
        if pid == 0:
            try:
                os.chdir(self.work)
                os.execve(argv[0], argv, self.env)
            finally:
                os._exit(127)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 36, 148, 0, 0))
        thread = threading.Thread(target=self.server.serve_forever, args=(0.03,), daemon=True)
        thread.start()
        try:
            self.exercise()
            row = self.report()
        finally:
            self.finish_stream.set()
            with contextlib.suppress(OSError, RuntimeError):
                os.write(self.fd, b"\x03")
                self.pump(0.1)
                os.write(self.fd, b"\x03")
                self.pump(0.28)
            os.close(self.fd)  # close before waitpid to avoid a blocked macOS PTY
            if not os.waitpid(pid, os.WNOHANG)[0]:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGTERM)
                for _ in range(50):
                    if os.waitpid(pid, os.WNOHANG)[0]:
                        break
                    time.sleep(0.01)
                else:
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(pid, signal.SIGKILL)
                    os.waitpid(pid, 0)
            self.server.shutdown()
            self.server.server_close()
            thread.join()
        return row

    def report(self):
        sid, events = rollout(self.root)
        turns = [e["turn_id"] for e in events if e["type"] == "task_started"]
        done = [e for e in events if e["type"] == "item_completed"]
        if any(e.get("thread_id") != sid for e in done):
            self.errors.append("thread mismatch")
        note_turns = [turns.index(e["turn_id"]) + 1 for e in done
                      if e["item"]["type"] == "UserMessage" and NOTE in str(e["item"])]
        codes = [e["item"].get("exit_code") for e in done if e["item"].get("id") == "call_1"]
        gate = (self.work / "gate").read_text().splitlines()

        def counts(needle, role="user"):
            return [sum(t.count(needle) for r, _, t in messages if role is None or r == role)
                    for _, messages in self.requests]

        hits = counts(NOTE)
        first = next((ms for (ms, _), n in zip(self.requests, hits) if n), None)
        ids = {i for _, messages in self.requests for r, i, t in messages if r == "user" and NOTE in t}
        checked = dict(
            case=self.case, run=self.run, unix=self.unix, gate=gate, tool_codes=codes, starts=len(turns),
            complete=sum(e["type"] == "task_complete" for e in events),
            aborted=sum(e["type"] == "turn_aborted" for e in events),
            note_turns=note_turns, user_hits=hits, user_ids=len(ids),
            other_hits=sum(counts(NOTE, None)) - sum(hits),
            request_ms=[ms for ms, _ in self.requests], title_calls=self.titles,
            title_note_hits=self.title_note, title_body_hits=self.title_body,
            gate_ms=self.gated, paste_ms=self.pastes, key_ms=self.keys, release_ms=self.released,
            delay_ms=first - self.keys[0] if first and self.keys else None,
            labels=sorted(self.gui), errors=self.errors,
        )
        if self.pre_abort is not None:
            checked.update(aborted_before_release=self.pre_abort,
                           end_after_abort=self.pre_abort and "end" in gate)
        if self.case == "queue":
            checked.update(queue_ok=self.queue_ok)
        if self.case == "two-notes":
            checked.update(second_hits=counts(SECOND))
        if self.case == "framed":
            checked.update(frame_hits=counts(FRAME))
        if "stream" in self.case:
            checked.update(peer_closed_early=self.peer_closed, stream_release_ms=self.open_done)
        if self.case.startswith("skill-"):
            checked.update(catalog=counts(f"{SKILL}/SKILL.md", "developer"),
                           body=counts(BODY), body_any=counts(BODY, None),
                           mentions=counts(f"${SKILL}"))
            if self.case == "skill-picker":
                path = self.root / "cfg/mention_usage.json"
                checked.update(picked=path.exists() and f"{SKILL}/SKILL.md" in path.read_text())
        return checked


def differences(row):
    """Regression detector for this harness and version, never a delivery guarantee."""
    case = row["case"]
    interrupted = case in ("escape", "enter-esc", "tab-esc", "enter-ctrlc")
    no_note = case in (*NO_INPUT, "escape", "tab-esc", "enter-ctrlc")
    followup = case in (*TAB, "late", "typed-before-finish", "queue", "enter-esc") and not no_note
    expected = dict(gate=["start"] if interrupted else ["start", "end"],
                    tool_codes=[] if interrupted else [0], starts=1 + int(followup),
                    complete=1 + int(followup) - int(interrupted), aborted=int(interrupted),
                    other_hits=0, title_note_hits=0)
    if interrupted:
        # The turn may stop while the command remains alive. Keep both outcomes visible.
        expected.pop("gate")
        expected.pop("tool_codes")
        expected.update(aborted_before_release=True)
        if (row["gate"], row["tool_codes"]) not in ((["start"], []), (["start", "end"], [0])):
            return ["unexpected interrupted command state"]
    if no_note:
        expected.update(note_turns=[], user_ids=0, user_hits=[0] if interrupted else [0, 0])
    elif followup:
        expected.update(note_turns=[2], user_ids=1,
                        user_hits=[0, 1] if interrupted else [0, 0, 1])
    elif case == "duplicate":
        expected.update(note_turns=[1, 1], user_ids=2, user_hits=[0, 2])
    else:
        expected.update(note_turns=[1], user_ids=1,
                        user_hits={"history": [0, 1, 1], "stream": [0, 0, 1]}.get(case, [0, 1]))
    if case == "queue":
        expected.update(queue_ok=True)
    if case == "typed-before-finish" and not row["paste_ms"][0] < row["release_ms"] < row["key_ms"][0]:
        return ["typed-before-finish timing failed"]
    if case not in (*NO_INPUT, "late", "typed-before-finish") and not case.startswith("stream"):
        if not row["gate_ms"] <= row["key_ms"][0] < row["release_ms"]:
            return ["input outside gate"]
    if case == "two-notes":
        expected.update(second_hits=[0, 1])
    if case == "framed":
        expected.update(frame_hits=[0, 1])
    if "stream" in case:
        expected.update(peer_closed_early=case in ("stream", "tool-stream"))
    if case.startswith("skill-"):
        body = [1, 1] if case == "skill-initial" else [0, 0, 1] if followup else [0, 0]
        catalog = [int(case not in MID)] * 2 + ([1] if followup else [])
        expected.update(body=body, body_any=body, catalog=catalog,
                        mentions=[0, 0] if case == "skill-plain" else
                        [1, 1] if case == "skill-initial" else expected["user_hits"])
    if case == "skill-picker":
        expected.update(picked=True)
    return ["unexpected " + key for key, value in expected.items() if row[key] != value]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--unix", action="store_true", help="Run an owned app-server and TUI --remote")
    parser.add_argument("--check", action="store_true", help="Compare to measured CLI 0.178.0 behavior")
    args = parser.parse_args()
    codex = shutil.which("codex")
    if not codex or args.repeat < 1:
        parser.error("Install Codex CLI and pass a positive --repeat.")
    with tempfile.TemporaryDirectory(prefix="tui-ver-") as tmp:
        path = Path(tmp).resolve()
        version = subprocess.check_output([codex, "--version"], env=make_env(path),
                                          cwd=path, text=True, timeout=5).strip()
    failed = False
    for run in range(1, args.repeat + 1):
        for case in args.cases:
            with tempfile.TemporaryDirectory(prefix="tui-test-") as tmp:
                try:
                    row = Trial(Path(tmp).resolve(), case, run, codex, args.unix).execute()
                    if args.check:
                        row["errors"].extend(differences(row))
                except Exception as exc:
                    row = dict(case=case, run=run, errors=[type(exc).__name__])
                print(json.dumps(dict(version=version, **row)), flush=True)
                failed |= bool(row["errors"])
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
