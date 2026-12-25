#!/usr/bin/env python3
"""Exercise Claude Code stream-json against a deterministic loopback Messages server.

Requires a trusted native macOS binary and sandbox-exec. No account is used.
The fixture deliberately chooses the patch. Results measure the runtime, not an LLM.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import platform
import secrets
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GOAL = "In routes.json map GET /orders to list and POST /orders to create. Reject other methods."
KEY = "GET /legacy-v1/orders.json"
NOTE = f"Bitte erhalte {KEY} als Alias für list. Keine anderen alten Routen."
FRAME = ("Nur Kontext zum laufenden Auftrag. Führe deinen aktuellen Schritt zu Ende, "
         "berücksichtige danach diesen Hinweis und setze das ursprüngliche Ziel fort. ")
CASES = {
    # Number of user-note occurrences in each request, expected alias outcome.
    "control": ([0, 0, 0], False),
    "short_early": ([0, 1, 1], True),
    "short_late": ([0, 1, 1], True),
    "framed_early": ([0, 1, 1], True),
    "framed_late": ([0, 1, 1], True),
    "duplicate": ([0, 2, 2], True),
    "withheld": ([0, 0, 1], False),
    "ignored": ([0, 1, 1], False),
    "lost_goal": ([0, 1, 1], True),
}
SANDBOX = "/usr/bin/sandbox-exec"
GATE = """echo start >> progress
for i in {1..400}; do test -f release && break; sleep .025; done
test -f release || exit 3
echo end >> progress
echo GATE_FINISHED
"""
TOOL = "/bin/bash "
ROUTES = {"GET /orders": "list", "POST /orders": "create"}


def count_user_text(messages, needle):
    """Count only user text, excluding assistant messages and tool results."""
    total = 0
    for message in messages:
        if message["role"] != "user":
            continue
        blocks = message["content"]
        if isinstance(blocks, str):
            total += blocks.count(needle)
        else:
            total += sum(block["text"].count(needle) for block in blocks if block["type"] == "text")
    return total


def classify(counts, primary, alias):
    if not primary:
        return "primary-failed"
    if not any(counts):
        return "no-note"
    # Each request contains conversation history. Do not sum [0, 1, 1].
    if max(counts) > 1:
        return "duplicate"
    if counts[1:2] != [1]:
        return "after-first-boundary"
    return "both-pass" if alias else "alias-failed-despite-input"


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def event(self, kind, **data):
        data["type"] = kind
        self.wfile.write(f"event: {kind}\ndata: {json.dumps(data)}\n\n".encode())

    def do_POST(self):
        state = self.server
        size = int(self.headers.get("content-length", "0"))
        if (self.path.split("?")[0] != "/v1/messages" or not 1 <= size <= 1_000_000
                or self.headers.get("x-api-key") != state.token):
            self.send_error(403)
            return
        body = json.loads(self.rfile.read(size))
        if not body.get("stream") or [tool["name"] for tool in body["tools"]] != ["Bash"]:
            self.send_error(400)
            return
        messages = body["messages"]
        n = count_user_text(messages, KEY)
        state.requests.append({
            "at": time.monotonic(),
            "count": n,
            "goal_count": count_user_text(messages, GOAL),
            "wrapper": count_user_text(messages, "Address the message above as you continue this turn."),
            "gate_result": any(
                block.get("type") == "tool_result" and "GATE_FINISHED" in str(block["content"])
                and not block.get("is_error") for m in messages if isinstance(m["content"], list)
                for block in m["content"]),
        })
        number = len(state.requests)
        if number == 2 and state.case == "withheld":
            state.in_second.set()
            if not state.sent.wait(5):
                self.send_error(500)
                return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.event("message_start", message=dict(
            id=f"msg_{number}", type="message", role="assistant", model=body["model"],
            content=[], stop_reason=None, stop_sequence=None, usage=dict(input_tokens=42, output_tokens=0)))
        if number <= 2:
            patch = "both.sh" if n and state.case != "ignored" else "new.sh"
            if state.case == "lost_goal":
                patch = "alias.sh"
            command = TOOL + ("gate.sh" if number == 1 else patch)
            self.event("content_block_start", index=0, content_block=dict(
                type="tool_use", id=f"toolu_{number}", name="Bash", input={}))
            self.event("content_block_delta", index=0, delta=dict(
                type="input_json_delta", partial_json=json.dumps(dict(command=command))))
            reason = "tool_use"
        else:
            self.event("content_block_start", index=0, content_block=dict(type="text", text=""))
            self.event("content_block_delta", index=0, delta=dict(type="text_delta", text="Done."))
            reason = "end_turn"
        self.event("content_block_stop", index=0)
        self.event("message_delta", delta=dict(stop_reason=reason, stop_sequence=None),
                   usage=dict(output_tokens=9))
        self.event("message_stop")


def profile(binary, root, port):
    # Literal paths are quoted as Scheme strings. Only the fixture port is reachable.
    def path(p):
        return json.dumps(str(p), ensure_ascii=False)

    return f"""(version 1)
(allow default)
(deny network*)
(allow network-outbound (remote ip "localhost:{port}"))
(deny file-read* (subpath "/Users"))
(allow file-read* (literal {path(binary)}) (subpath {path(root)}))
(deny file-write*)
(allow file-write* (subpath {path(root)}) (literal "/dev/null"))
(deny mach-lookup (global-name "com.apple.securityd"))"""


def run_cli(binary, root, server):
    port = server.server_port
    env = dict(PATH="/usr/bin:/bin", HOME=str(root), TMPDIR=str(root), SHELL="/bin/bash",
               USER="fixture", CLAUDE_CONFIG_DIR=str(root / ".claude"), CLAUDE_CODE_TMPDIR=str(root),
               ANTHROPIC_API_KEY=server.token, ANTHROPIC_BASE_URL=f"http://127.0.0.1:{port}",
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", CLAUDE_CODE_SIMPLE="1",
               DISABLE_TELEMETRY="1", DISABLE_UPDATES="1", DO_NOT_TRACK="1",
               CLAUDE_CODE_SKIP_PROMPT_HISTORY="1")
    cmd = [SANDBOX, "-p", profile(binary, root, port), str(binary),
           "-p", "--bare", "--input-format", "stream-json", "--output-format", "stream-json",
           "--verbose", "--no-session-persistence", "--replay-user-messages",
           "--model", "claude-sonnet-5-6", "--setting-sources", "",
           "--permission-mode", "dontAsk", "--tools", "Bash", "--allowedTools",
           *[f"Bash({TOOL}{file})" for file in ("gate.sh", "new.sh", "both.sh", "alias.sh")], "--max-turns", "4"]
    case = server.case
    (root / "gate.sh").write_text(GATE)
    for name, routes in [("new", ROUTES), ("both", {**ROUTES, KEY: "list"}), ("alias", {KEY: "list"})]:
        (root / f"{name}.sh").write_text(
            f"echo '{json.dumps(routes)}' > routes.json\necho wrote >> patches\n")
    proc = subprocess.Popen(cmd, cwd=root, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)

    def send(text):
        proc.stdin.write(json.dumps(dict(type="user", message=dict(role="user", content=text))) + "\n")
        proc.stdin.flush()

    progress = root / "progress"
    sent = None
    try:
        send(GOAL)
        deadline = time.monotonic() + 8
        while not progress.exists() or not progress.read_text():
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("Gate did not start. Check binary version, sandbox and Bash permissions.")
            time.sleep(.005)
        started = time.monotonic()
        if case == "withheld":
            (root / "release").touch()
            if not server.in_second.wait(6):
                raise RuntimeError("Second request did not reach the fixture.")
        else:
            time.sleep(.24 if case.endswith("_late") else .03)
            if progress.read_text() != "start\n":
                raise RuntimeError("Failed to synchronize with the running tool.")
        if case != "control":
            sent = time.monotonic()
            send((FRAME if case.startswith("framed") else "") + NOTE)
            if case == "duplicate":
                send(NOTE)
            if case == "withheld":
                time.sleep(.1)
                server.sent.set()
        if case != "withheld":
            time.sleep(max(0, started + .32 - time.monotonic()))
            (root / "release").touch()
        out, _ = proc.communicate(timeout=10)
        if proc.returncode:
            raise RuntimeError(f"CLI exited with code {proc.returncode}.")
    finally:
        server.sent.set()
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate(timeout=3)
    records = [json.loads(line) for line in out.split("\n") if line]
    requests = server.requests
    first = next((r["at"] for r in requests if r["count"]), None)
    routes = json.loads((root / "routes.json").read_text()) if (root / "routes.json").is_file() else {}
    primary = (all(routes.get(k) == v for k, v in ROUTES.items())
               and not set(routes) - set(ROUTES) - {KEY})
    alias = routes.get(KEY) == "list"
    counts = [r["count"] for r in requests]
    return {
        "case": case,
        "version": next((r["claude_code_version"] for r in records if r.get("subtype") == "init"), None),
        "gate_once": progress.read_text() == "start\nend\n",
        "patch_once": (root / "patches").is_file() and (root / "patches").read_text() == "wrote\n",
        "sent_after_start_ms": round(1000 * (sent - started), 1) if sent else None,
        "sent_to_first_input_ms": round(1000 * (first - sent), 1) if first and sent else None,
        "requests": len(requests),
        "results": sum(r["type"] == "result" and r.get("subtype") == "success" for r in records),
        "note_counts": counts,
        "goal_counts": [r["goal_count"] for r in requests],
        "note_replays": sum(r.get("isReplay") is True and NOTE in str(r["message"]) for r in records),
        "gate_result_in_second": len(requests) >= 2 and requests[1]["gate_result"],
        "context_wrapper_in_second": len(requests) >= 2 and bool(requests[1]["wrapper"]),
        "primary": primary,
        "alias": alias,
        "classification": classify(counts, primary, alias),
    }


def trial(binary, case):
    with tempfile.TemporaryDirectory(prefix="claude-fixture-") as base:
        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
            server.case = case
            server.token = secrets.token_hex(24)
            server.requests = []
            server.in_second = threading.Event()
            server.sent = threading.Event()
            threading.Thread(target=server.serve_forever, args=(.03,), daemon=True).start()
            try:
                return run_cli(binary, Path(base).resolve(), server)
            finally:
                server.shutdown()


def matches(row):
    counts, alias = CASES[row["case"]]
    primary = row["case"] != "lost_goal"
    return (row["note_counts"] == counts and row["primary"] == primary and row["alias"] == alias
            and row["gate_once"] and row["patch_once"] and row["gate_result_in_second"]
            and row["goal_counts"] == [1, 1, 1] and row["results"] == 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claude", required=True, type=Path, help="Trusted native Claude Code executable")
    parser.add_argument("--runs", type=int, default=3, choices=range(1, 21), metavar="1..20")
    parser.add_argument("--out", type=Path, help="Write new JSON result file, without raw sessions")
    args = parser.parse_args()
    binary = args.claude.resolve()
    if sys.platform != "darwin" or not Path(SANDBOX).is_file():
        parser.error("This probe requires macOS and sandbox-exec. It will not run without isolation.")
    if not binary.is_file() or not os.access(binary, os.X_OK):
        parser.error("Pass the full path of a trusted native Claude Code executable.")
    if args.out and args.out.exists():
        parser.error("Choose a new results path.")
    report = {"fixture": "Claude Code stream-json, synthetic Messages responses, macOS loopback",
              "time_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "system": f"macOS {platform.mac_ver()[0]} {platform.machine()}", "rows": []}
    for iteration in range(1, args.runs + 1):
        for case in CASES:
            row = trial(binary, case)
            row.update(iteration=iteration, matches_prediction=matches(row))
            report["rows"].append(row)
            print(iteration, case, row["note_counts"], row["classification"],
                  "expected" if row["matches_prediction"] else "UNEXPECTED", flush=True)
    for case in CASES:
        times = [r["sent_to_first_input_ms"] for r in report["rows"]
                 if r["case"] == case and r["sent_to_first_input_ms"] is not None]
        if times:
            print(f"{case}: median write to first request with note {statistics.median(times):.1f} ms")
    if args.out:
        with args.out.open("x", encoding="utf-8") as file:
            json.dump(report, file, indent=2)
            file.write("\n")
    return 0 if all(r["matches_prediction"] for r in report["rows"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
