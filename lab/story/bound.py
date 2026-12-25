"""Replay the archive note in one isolated Codex turn with a scripted loopback model."""

import argparse
import hashlib
import json
import select
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from contextpins.install import install
from contextpins.notes import Book, compose, recorder
from contextpins.session import _prefix
from lab.fixture import Fixture, count_note
from lab.independent.product_pty import Terminal
from lab.runtime import wait_until
from lab.shared import shared
from lab.story.archive_story import (
    ARCHIVE,
    BOM_LINE,
    CSV_TESTS,
    DATA,
    FIXTURE,
    IMPORTER,
    JSON_LINES,
    JSON_TEST,
    NOTE,
    ORIGINAL,
    check,
)

GOAL = "Add JSON Lines support to importer.py and run the JSON Lines test."
GATE = """import time
import unittest
from pathlib import Path

class Gate(unittest.TextTestResult):
    def startTest(self, test):
        super().startTest(test)
        with open("progress", "a") as out:
            print("start", file=out)
        deadline = time.monotonic() + 25
        while not Path("release").exists():
            if time.monotonic() > deadline:
                raise TimeoutError("Test was never released.")
            time.sleep(0.01)

    def addSuccess(self, test):
        super().addSuccess(test)
        with open("progress", "a") as out:
            print("end", file=out)

unittest.main(module=None, testRunner=unittest.TextTestRunner(resultclass=Gate, verbosity=2))
"""


class Model:
    fault = ""

    def __init__(self):
        self.copies = []
        self.targets = []

    def decide(self, request, meta):
        items = request["input"]
        if not request.get("tools"):
            check(not count_note(items, NOTE), "Note in auxiliary request.")
            return None, "Sales importer"
        self.targets.append((meta["thread_id"], meta["turn_id"]))
        self.copies.append(count_note(items, NOTE))
        check(self.copies == [0, 1, 1][: len(self.copies)], "Unexpected note count or extra request.")
        check(count_note(items, GOAL) == 1, "Original goal missing or duplicated.")
        if len(self.copies) == 1:
            edit = f"from pathlib import Path; Path('importer.py').write_text({IMPORTER!r})"
            command = f"python3 -B -c {shlex.quote(edit)} && python3 -B gate.py {ORIGINAL}"
        else:
            check(count_note(items, self.expected) == 1, "Expected the full bound note once.")
            outputs = [str(i["output"]) for i in items if i.get("type") == "function_call_output"]
            check("Ran 1 test" in outputs[-1] and "OK" in outputs[-1], "JSON Lines test missing.")
            if len(self.copies) == 3:
                check("PASS " + ARCHIVE in outputs[-1], "Missing archive result.")
                return None, "Both tests passed."
            command = self.command + " && python3 -B -m unittest -v " + ORIGINAL
        return "exec_command", dict(cmd=command, yield_time_ms=30000, login=False)


def configure(root, env):
    (root / "work/.git").mkdir()
    env.update(
        CONTEXTPINS_HOME=str(root / "state"),
        NO_PROXY="127.0.0.1,localhost",
        HTTP_PROXY="http://127.0.0.1:1",
        HTTPS_PROXY="http://127.0.0.1:1",
    )
    with (root / "codex/config.toml").open("a") as config:
        config.write("\n[features]\nplugins=false\napps=false\nhooks=false\n")


def send(owner, entry):
    sessions = Path(owner.env["CONTEXTPINS_HOME"]) / "sessions"
    sessions.parent.mkdir(mode=0o700)
    sessions.mkdir(mode=0o700)
    (sessions / f"{_prefix(owner.work)}-000000000001.sock").symlink_to(owner.socket)
    terminal = Terminal([str(entry), "note", "--fixture", FIXTURE], owner.work, owner.env)

    def read():
        if not terminal.closed and select.select([terminal.fd], [], [], 0.01)[0]:
            terminal.read()
        return terminal.closed or "Context › " in terminal.plain()

    try:
        wait_until(read, label="interactive prompt")
        screen = terminal.plain()
        check(owner.turn in screen and owner.thread in screen and not terminal.closed, "Wrong target.")
        terminal.send((NOTE + "\n").encode())
        wait_until(terminal.exited, label="note delivery")
        check(terminal.status == 0, "Interactive note failed.")
    finally:
        terminal.close()


def replay(root, binary):
    work = root / "work"
    model = Model()
    with Fixture(model) as server, shared(root, server.url, binary, configure) as owner:

        def run(*args, expected=0):
            result = subprocess.run(
                args, cwd=work, env=owner.env, capture_output=True, text=True, timeout=10
            )
            check(result.returncode == expected, f"{Path(args[0]).name} exited {result.returncode}.")
            return result

        def status():
            (row,) = json.loads(run(entry, "status", "--json").stdout)
            check((row["thread"], row["turn"]) == (owner.thread, owner.turn), "Wrong binding.")
            check(row["note"] == NOTE and row["fixtures"] == [FIXTURE], "Wrong note.")
            check(row["delivery"] == "accepted", "Note was not accepted.")
            check(row["selection"] == "unpinned" and not row["pinned_watches"], "Unexpected pin.")
            return row["check"]

        version = run(binary, "--version").stdout.strip()
        entry = install(work / "bin", Path(__file__).resolve().parents[2] / "run")
        (work / FIXTURE).write_bytes(DATA)
        (work / "test_csv.py").write_text(CSV_TESTS)
        (work / "test_jsonl.py").write_text(JSON_TEST)
        (work / "gate.py").write_text(GATE)
        importer = work / "importer.py"
        importer.write_text(IMPORTER.replace("import json\n", "").replace(JSON_LINES, ""))
        owner.start(GOAL)
        progress = work / "progress"
        wait_until(lambda: progress.exists() and progress.read_text() == "start\n", label="JSONL test")
        send(owner, entry)
        opened = status()
        check(opened["state"] == "open" and progress.read_text() == "start\n", "Missed the gate.")
        # Build from the local CLI's generated ID and known files. Never execute request text.
        with Book(root / "state") as book:
            (row,) = book.items(work)
        model.expected = compose(row, entry)
        model.command = recorder(
            entry,
            row["id"],
            ARCHIVE,
            ["importer.py"],
            root=work,
            thread=owner.thread,
            fixtures={FIXTURE: hashlib.sha256(DATA).hexdigest()},
        )
        (work / "release").touch()
        owner.finish("steer")
        queued = owner.rpc("thread/queue/list", threadId=owner.thread)["data"]
        loaded = owner.rpc("thread/loaded/list", limit=2)["data"]
        (turn,) = owner.rpc("thread/turns/list", threadId=owner.thread, itemsView="notLoaded", limit=2)[
            "data"
        ]
        check(turn["id"] == owner.turn and turn["status"] == "completed", "Wrong completed turn.")
        check(not queued and loaded == [owner.thread], "Extra task.")
        metrics = owner.metrics()
        check(metrics == dict(turns=1, user_items=2, tool_exits=[0, 0]), "Unexpected runtime events.")
        check(model.targets == [(owner.thread, owner.turn)] * 3, "Changed thread or turn.")
        check(not server.errors and not server.closed_early, "Loopback fixture failed.")
        steps = progress.read_text().splitlines()
        check(steps == ["start", "end"], "Original test interrupted or repeated.")

    passed = status()
    check(passed["state"] == "pass" and passed["test"] == ARCHIVE, "Missing archive receipt.")
    check(passed["watches"] == [FIXTURE, "importer.py"], "Unexpected files.")
    check(importer.read_text() == IMPORTER and (work / FIXTURE).read_bytes() == DATA, "File drift.")
    importer.write_text(IMPORTER.replace(BOM_LINE, ""))
    stale = status()
    check(stale["state"] == "stale" and stale["changed_or_missing"] == ["importer.py"], "Missed drift.")
    unit = ["python3", "-B", "-m", "unittest", "-v"]
    check("OK" in run(*unit, ORIGINAL).stderr, "JSON Lines regression.")
    check("FAILED (failures=1)" in run(*unit, ARCHIVE, expected=1).stderr, "Expected archive failure.")
    receipt = work / ".contextpins" / (row["id"] + ".json")
    previous = receipt.read_bytes()
    terminal = Terminal([str(entry), "recheck", row["id"][:8]], work, owner.env)
    try:

        def review():
            if not terminal.closed and select.select([terminal.fd], [], [], 0.01)[0]:
                terminal.read()
            return terminal.closed or "[y/N]" in terminal.plain()

        wait_until(review, label="recheck confirmation")
        for marker in (ARCHIVE, FIXTURE, "importer.py"):
            check(marker in terminal.plain(), "Missing file or test from preview.")
        terminal.send(b"y\n")
        wait_until(terminal.exited, label="local recheck")
        check(terminal.status == 1, "The changed importer should fail the local recheck.")
    finally:
        terminal.close()
    check(receipt.read_bytes() == previous and status() == stale, "The original recording changed.")
    (updated,) = json.loads(run(entry, "status", "--json").stdout)
    local = updated["local_check"]
    check(local["state"] == "fail" and local["test"] == ARCHIVE, "Local regression missed.")
    return dict(
        version=version,
        gate=steps,
        delivery=row["state"],
        copies=model.copies,
        queued=len(queued),
        **metrics,
        original=ORIGINAL,
        test=passed["test"],
        states=[result["state"] for result in (opened, passed, stale)],
        changed=stale["changed_or_missing"],
        jsonl_after_edit="pass",
        archive_after_edit="fail",
        recheck=local["state"],
        original_recording_unchanged=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", default="codex")
    binary = shutil.which(parser.parse_args().codex)
    if not binary:
        parser.error("Provide a local Codex CLI with --codex.")
    with tempfile.TemporaryDirectory(prefix="bound-") as tmp:
        row = replay(Path(tmp).resolve(), Path(binary).absolute())
    print(json.dumps(row))


if __name__ == "__main__":
    main()
