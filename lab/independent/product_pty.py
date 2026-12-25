#!/usr/bin/env python3
"""Exercise the installed ContextPins in independent PTYs using only the local tui_probe fixture.

Requires Codex CLI 0.178.0 or 0.180.0, Python 3.9+, POSIX ptys, pgrep and ps. All sessions,
prompts and response streams are synthetic. Prints redacted JSON counts and timings.
"""

import argparse
import contextlib
import fcntl
import json
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "lab/independent"))
import tui_probe as fixture  # noqa: E402

ANSI = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
QUERIES = (
    (b"\x1b[6n", b"\x1b[1;1R"),
    (b"\x1b[?u", b"\x1b[?0u"),
    (b"]11;?", b"\x1b]11;rgb:0000/0000/0000\x1b\\"),
    (b"]10;?", b"\x1b]10;rgb:ffff/ffff/ffff\x1b\\"),
)
CASES = ("note", "draft", "late", "late-draft", "duplicate", "two")
PROMPT = b"PINTEST$ "


class Terminal:
    def __init__(self, argv, cwd, env):
        self.socket_dir = (env["CONTEXTPINS_HOME"] + "/sessions/").encode()
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(argv[0], argv, env)
            finally:
                os._exit(127)
        self.output = bytearray()
        self.closed = False
        self.server = None
        self.status = None

    def resize(self):
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 36, 148, 0, 0))

    def send(self, data):
        os.write(self.fd, data)

    def read(self):
        try:
            data = os.read(self.fd, 65536)
        except OSError:
            data = b""
        if not data:
            self.closed = True
            return
        self.output.extend(data)
        for query, answer in QUERIES:
            if query in data:
                self.send(answer)

    def plain(self):
        return ANSI.sub(b"", bytes(self.output)).decode("utf-8", "replace").replace("\r", "")

    def own_server(self):
        # The wrapper starts app-server in its own session. Identify only a
        # direct child of this test's still-owned wrapper, never a global daemon.
        children = subprocess.run(
            ["/usr/bin/pgrep", "-P", str(self.pid)],
            capture_output=True,
            env={"PATH": "/usr/bin:/bin"},
            timeout=2,
        ).stdout.split()
        for pid in map(int, children):
            with contextlib.suppress(ProcessLookupError):
                if os.getpgid(pid) == pid == os.getsid(pid):
                    self.server = pid
                    return

    def same_server(self):
        if not alive(self.server):
            return False
        command = subprocess.run(
            ["/bin/ps", "-ww", "-p", str(self.server), "-o", "command="],
            capture_output=True,
            env={"PATH": "/usr/bin:/bin"},
            timeout=2,
        ).stdout
        return b"app-server --listen unix://" + self.socket_dir in command

    def exited(self):
        if self.status is None:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.status = os.waitstatus_to_exitcode(status)
        return self.status is not None

    def close(self, is_wrapper=False):
        if is_wrapper and not self.server and not self.exited():
            self.own_server()
        if not self.closed:
            with contextlib.suppress(OSError):
                self.send(b"\x03" if is_wrapper else b"\x04")
                time.sleep(0.13)
                if is_wrapper:
                    self.send(b"\x03")
        until = time.monotonic() + 6
        while not self.exited() and time.monotonic() < until:
            if self.closed:
                time.sleep(0.03)
            elif select.select([self.fd], [], [], 0.03)[0]:
                self.read()
        os.close(self.fd)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if self.same_server():
                with contextlib.suppress(ProcessLookupError):
                    if os.getsid(self.server) == self.server:
                        os.killpg(self.server, sig)
            if not self.exited():
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(self.pid, sig)
            if self.exited() and not alive(self.server):
                break
            time.sleep(0.2)
        if not self.exited():
            os.waitpid(self.pid, 0)
        if alive(self.server):
            raise RuntimeError("private app-server did not exit")


def alive(pid):
    if pid:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            pass
    return False


class Product(fixture.Trial):
    def __init__(self, root, case, run, codex):
        super().__init__(root, case, run, codex)
        state, binaries = root / "s", root / "bin"
        state.mkdir(mode=0o700)
        binaries.mkdir()
        (binaries / "codex").symlink_to(codex)
        installed = root / "installed"
        self.env.update(
            CONTEXTPINS_HOME=str(state),
            PATH=os.pathsep.join((str(installed), str(binaries), self.env["PATH"])),
            PS1=PROMPT.decode(),
            PS2="PINMORE> ",
        )
        self.binary = str(installed / "contextpins")
        self.jobs = [self]
        if case == "two":
            # Use two real app servers. Only the working directory, installed
            # binary and ContextPins state are shared. Each owns a distinct rollout.
            other = root / "other"
            other.mkdir()
            control = fixture.Trial(other, "control", run, codex)
            config = other / "cfg/config.toml"
            config.write_text(config.read_text().replace(str(control.work), str(self.work)))
            control.work = self.work
            control.env.update(CONTEXTPINS_HOME=str(state), PATH=self.env["PATH"])
            self.jobs.append(control)
        self.terminals = []
        self.stage = "version"

    def wait(self, seconds, until=None, label=None):
        if label:
            self.stage = label
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if until and until():
                return
            fds = {t.fd: t for t in self.terminals if not t.closed}
            if len(fds) != len(self.terminals):
                raise RuntimeError("early terminal exit")
            for fd in select.select(list(fds), [], [], 0.01)[0]:
                fds[fd].read()
        if until and not until():
            raise TimeoutError(self.stage)

    def shell(self, command, cue=None):
        self.note.output.clear()
        self.note.send((command + "\n").encode())
        self.wait(5, lambda: (cue or PROMPT) in self.note.output, command.split()[1])
        return self.note.plain()

    def status(self):
        output = self.shell("contextpins status --json")
        return json.loads(next(line for line in output.splitlines() if line.startswith("[")))

    def check(self, ok, label):
        if not ok:
            self.errors.append(label)

    def end_turn(self):
        self.release()
        for job in self.jobs:
            self.wait(
                6,
                lambda job=job: any(e["type"] == "task_complete" for e in fixture.rollout(job.root)[1]),
                "task completion",
            )

    def start_job(self, job, prompt, number):
        self.wait(8, lambda: b"Open a second terminal" in job.ui.output, "app-server startup")
        job.ui.own_server()
        if not job.ui.same_server():
            raise RuntimeError("did not find owned app-server")
        self.wait(8, lambda: "›" in job.ui.plain(), "composer")
        self.wait(0.22)
        job.ui.send(b"\x1b[200~" + prompt.encode() + b"\x1b[201~")
        self.wait(0.15)
        job.ui.send(b"\r")
        gate = self.work / "gate"
        self.wait(8, lambda: gate.exists() and gate.read_text() == "start\n" * number, "command start")
        job.gated = job.ms()
        self.wait((0.05, 0.25, 0.45)[(self.run - 1) % 3])

    def exercise(self):
        if self.case == "two":
            self.start_job(self.jobs[1], fixture.SECOND, 1)
        self.start_job(self, fixture.BASE, len(self.jobs))
        sid, events = fixture.rollout(self.root)
        (turn,) = [e["turn_id"] for e in events if e["type"] == "task_started"]
        draft = self.case in ("draft", "late-draft")
        late = self.case in ("late", "late-draft")
        cue = "Context › ".encode()
        if self.case == "two":
            options = self.shell("contextpins note", b"Choose the matching thread number")
            self.check("[invoice]" in options and "[backup]" in options, "session labels")
            targets = re.findall(r"^\[(\d+)\] .*?\n  Thread (\S+)\n  Turn   (\S+)", options, re.M)
            self.check(len(targets) == 2, "target count")
            (chosen,) = [index for index, thread, tid in targets if (thread, tid) == (sid, turn)]
            self.note.output.clear()
            self.note.send((chosen + "\n").encode())
            self.wait(5, lambda: cue in self.note.output, "chosen target")
            text = self.note.plain()
        else:
            text = self.shell("contextpins note" + (" --draft" if draft else ""), cue)
        self.check(sid in text and turn in text, "displayed target")
        if self.case == "two":
            self.check("[invoice]" in text and "[backup]" not in text, "selected label")
        self.pastes.append(self.ms())
        self.note.send(fixture.NOTE.encode())
        self.wait(0.08)
        if self.case == "late":
            self.end_turn()
            self.wait(0.15)
        self.keys.append(self.ms())
        self.note.send(b"\n")
        self.wait(5, lambda: PROMPT in self.note.output, "note response")
        (row,) = self.status()
        self.check(row["thread"] == sid and row["turn"] == turn, "receipt target")
        if draft:
            self.check(row["delivery"] == "draft", "draft state")
            if self.case == "late-draft":
                self.end_turn()
                self.wait(0.15)
            self.keys.append(self.ms())
            self.shell("contextpins send " + row["id"][:8])
            (row,) = self.status()
        if self.case == "duplicate":
            self.shell("contextpins note", "Context › ".encode())
            self.keys.append(self.ms())
            self.note.send(fixture.NOTE.encode() + b"\n")
            self.wait(5, lambda: PROMPT in self.note.output, "duplicate response")
            self.check(b"No duplicate sent" in self.note.output, "duplicate response")
            (row,) = self.status()
        self.check(row["delivery"] == ("closed" if late else "accepted"), "delivery")
        self.check(row["check"]["state"] == "open", "evidence")
        if not late:
            self.check((self.work / "gate").read_text() == "start\n" * len(self.jobs), "still running")
            self.end_turn()
        self.wait(1)
        result = self.report()
        result["delivery"] = row["delivery"]
        result["right_target"] = not any("target" in err for err in self.errors)
        result["check"] = row["check"]["state"]
        expected = 0 if late else 1
        self.check(self.gated <= self.pastes[0] < self.released, "typed outside command")
        self.check((self.keys[-1] > self.released) == late, "submit timing")
        self.check(row["thread"] == sid and row["turn"] == turn, "final target")
        self.check(row["note"] == fixture.NOTE, "saved text")
        self.check_result(result, expected)
        if self.case == "two":
            control = self.jobs[1].report()
            self.check_result(control, 0)
            self.check(not control["errors"], "control report")
            result.update(
                chosen=int(chosen),
                control_hits=control["user_hits"],
                control_starts=control["starts"],
                control_complete=control["complete"],
                control_tool_codes=control["tool_codes"],
            )
        del result["unix"], result["labels"]
        return result

    def check_result(self, result, copies):
        size = len(self.jobs)
        expected = dict(
            gate=["start"] * size + ["end"] * size,
            tool_codes=[0],
            starts=1,
            complete=1,
            aborted=0,
            note_turns=[1] * copies,
            user_hits=[0, copies],
            user_ids=copies,
            other_hits=0,
            title_note_hits=0,
        )
        for key, value in expected.items():
            self.check(result[key] == value, result["case"] + " " + key)

    def execute(self):
        with contextlib.ExitStack() as stack:
            for job in self.jobs:
                stack.callback(job.server.server_close)
            version = subprocess.check_output(
                [self.codex, "--version"], env=self.env, cwd=self.work, text=True, timeout=5
            ).strip()
            if version not in ("codex-cli 0.178.0", "codex-cli 0.180.0"):
                raise RuntimeError("unexpected CLI version")
            self.stage = "install"
            subprocess.run(
                [sys.executable, "-IB", str(PROJECT / "run"), "install", str(Path(self.binary).parent)],
                env=self.env,
                cwd=self.work,
                capture_output=True,
                timeout=5,
                check=True,
            )
            for index, job in enumerate(self.jobs):
                args = [self.binary, "codex"]
                if self.case == "two":
                    args += ["--label", ("invoice", "backup")[index]]
                job.ui = Terminal(args, self.work, job.env)
                stack.callback(job.ui.close, True)
                self.terminals.append(job.ui)
                job.ui.resize()
            self.note = Terminal(["/bin/sh", "-i"], self.work, self.env)
            stack.callback(self.note.close)
            self.terminals.append(self.note)
            self.note.resize()
            for job in self.jobs:
                thread = threading.Thread(target=job.server.serve_forever, args=(0.03,), daemon=True)
                thread.start()
                stack.callback(thread.join)
                stack.callback(job.server.shutdown)
                stack.callback(job.finish_stream.set)
            stack.callback((self.work / "release").touch)
            return dict(version=version, **self.exercise())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--scratch", type=Path, default=None)
    args = parser.parse_args()
    codex = shutil.which("codex")
    if not codex or args.repeat < 1 or not Path("/usr/bin/pgrep").exists():
        parser.error("Provide codex-cli 0.178.0 or 0.180.0, pgrep and a positive repeat count")
    failed = False
    for run in range(1, args.repeat + 1):
        for case in args.cases:
            with tempfile.TemporaryDirectory(dir=args.scratch, prefix="") as tmp:
                trial = Product(Path(tmp).resolve(), case, run, codex)
                try:
                    row = trial.execute()
                except Exception as exc:
                    row = dict(case=case, run=run, stage=trial.stage, errors=[type(exc).__name__])
                print(json.dumps(row), flush=True)
                failed |= bool(row["errors"])
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
