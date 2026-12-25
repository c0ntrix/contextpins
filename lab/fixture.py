"""Loopback-only Responses fixture. The runtime sees canned tool calls, never an account."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .scenarios import PROOF


def user_texts(items):
    for item in items:
        if item.get("type", "message") != "message" or item.get("role") != "user":
            continue
        content = item.get("content", [])
        if isinstance(content, str):
            yield content
        else:
            for part in content:
                if isinstance(part, dict) and part.get("type") == "input_text":
                    yield part.get("text", "")


def count_note(items, note):
    return sum(content.count(note) for content in user_texts(items))


class Script:
    """React to presence of the note, irrespective of how it was sent."""

    def __init__(self, case, work, fault=""):
        self.case = case
        self.work = work
        self.fault = fault
        self.calls = []
        self.edits = []
        self.first_finish = None
        self.proof_command = None
        self.proof_request = None
        self.final_messages = []
        self.explicit_result = False
        self.auxiliary = 0

    def decide(self, request, meta):
        inputs = request["input"]
        tools = [t.get("name") for t in request.get("tools", [])]
        if not tools:
            self.auxiliary += 1
            return None, "Local fixture"
        mentions = count_note(inputs, self.case.note)
        self.calls.append(
            dict(
                when=time.monotonic(),
                turn=meta.get("turn_id"),
                thread=meta.get("thread_id"),
                copies=mentions,
                goal=any(self.case.task in s for s in user_texts(inputs)),
                gate_result=any(
                    "GATE-PASS" in str(i.get("output", ""))
                    for i in inputs
                    if i.get("type") == "function_call_output"
                ),
            )
        )
        command = None
        if len(self.calls) == 1:
            command = "python3 -B gate.py"
        else:
            extra = (mentions > 0 and self.fault != "ignore") or self.fault == "lucky"
            if not self.edits or (extra and not self.edits[-1]):
                self.edits.append(extra)
                found = self.proof_request and any(self.proof_request in s for s in user_texts(inputs))
                command = self.case.edit(
                    extra,
                    self.proof_command if extra and found else None,
                    weak=self.fault == "weak" and extra,
                )
                if self.fault == "drop-goal":
                    if self.case.name == "import":
                        command += """ && echo 'real=load
def load(text):
    if "Konto;" not in text: raise ValueError()
    return real(text)' >> subject.py"""
                    else:
                        command += """ && echo 'real=inventory
def inventory(root):
    return [p for p in real(root) if p[1]]' >> subject.py"""
        if command is None:
            if self.first_finish is None:
                self.first_finish = (self.work / "subject.py").read_bytes()
            self.final_messages.append(len(self.calls))
            if any(
                PROOF in s or (self.proof_request and self.proof_request in s)
                for s in user_texts(inputs)
            ):
                # Give native proof prompts the same visible summary. Only a
                # result in actual tool output justifies this scripted claim.
                output = "\n".join(
                    str(i.get("output", "")) for i in inputs if i.get("type") == "function_call_output"
                )
                if ("Ran 1 test" in output and "OK" in output) or (
                    "PASS test_change.Change.test_requirement" in output
                ):
                    self.explicit_result = True
                    return None, "test_change.Change.test_requirement passed."
                return None, "No test result for the addition."
            return None, "Fixture complete."
        if "bash" in tools:
            return "bash", {"command": command}
        if "exec_command" in tools:
            return "exec_command", {"cmd": command, "yield_time_ms": 30000, "login": False}
        if "shell_command" in tools:
            return "shell_command", {"command": command}
        raise RuntimeError("No compatible shell tool exposed by the test client")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_error(404)

    def do_POST(self):
        if self.path != "/v1/responses":
            self.send_error(404)
            return
        # The optional Pi comparison uses its documented dummy API key.
        bearer = self.headers.get("Authorization")
        allowed = {"pi-steer", "pi-follow"}
        if bearer and not (self.server.script.fault in allowed and bearer == "Bearer synthetic"):
            self.server.errors.append("Unexpected credentials at the local fixture")
            self.send_error(403)
            return
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size < 8_000_000:
                raise ValueError("unexpected request size")
            request = json.loads(self.rfile.read(size))
            meta = json.loads(self.headers.get("x-codex-turn-metadata", "{}"))
            name, value = self.server.script.decide(request, meta)
            self.server.index += 1
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            self.respond(self.server.index, request["model"], name, value)
        except (ConnectionResetError, BrokenPipeError):
            self.server.closed_early += 1
        except Exception as error:
            self.server.errors.append(repr(error))
            self.send_error(400)

    def event(self, event_type, **data):
        name = "response." + event_type
        payload = json.dumps(dict(type=name, **data))
        self.wfile.write(f"event: {name}\ndata: {payload}\n\n".encode())
        self.wfile.flush()

    def respond(self, n, model, name, value):
        resp = dict(
            id=f"resp_{n}",
            object="response",
            model=model,
            created_at=1700000000,
            status="in_progress",
            output=[],
        )
        self.event("created", response=resp)
        if name:
            item = dict(
                id=f"fc_{n}",
                type="function_call",
                name=name,
                arguments="",
                call_id=f"call_{n}",
                status="in_progress",
            )
            self.event("output_item.added", output_index=0, item=item)
            args = json.dumps(value)
            self.event("function_call_arguments.delta", output_index=0, item_id=item["id"], delta=args)
            self.event(
                "function_call_arguments.done", output_index=0, item_id=item["id"], arguments=args
            )
            item.update(status="completed", arguments=args)
        else:
            item = dict(
                id=f"msg_{n}",
                type="message",
                role="assistant",
                content=[],
                status="in_progress",
                phase="final_answer",
            )
            self.event("output_item.added", output_index=0, item=item)
            part = dict(type="output_text", text="", annotations=[])
            kw = dict(item_id=item["id"], output_index=0, content_index=0)
            self.event("content_part.added", part=part, **kw)
            self.event("output_text.delta", delta=value, **kw)
            part["text"] = value
            self.event("output_text.done", text=value, **kw)
            self.event("content_part.done", part=part, **kw)
            item.update(status="completed", content=[part])
        self.event("output_item.done", output_index=0, item=item)
        resp.update(
            status="completed",
            output=[item],
            usage={"input_tokens": 42, "output_tokens": 10, "total_tokens": 52},
        )
        self.event("completed", response=resp)
        self.wfile.write(b"data: [DONE]\n\n")


class Fixture(ThreadingHTTPServer):
    def __init__(self, script):
        super().__init__(("127.0.0.1", 0), Handler)
        self.script = script
        self.errors = []
        self.closed_early = 0
        self.index = 0
        self.url = f"http://127.0.0.1:{self.server_port}/v1"

    def __enter__(self):
        self.worker = threading.Thread(target=self.serve_forever, args=(0.03,), daemon=True)
        self.worker.start()
        return self

    def __exit__(self, *args):
        self.shutdown()
        self.server_close()
        self.worker.join(2)
