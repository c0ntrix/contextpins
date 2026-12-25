"""Real, account-free Codex demo. Only synthetic files and scripted tool calls."""

import select
import shutil
import sys
import tempfile
from pathlib import Path

from lab.fixture import Fixture, Script
from lab.runtime import wait_until
from lab.scenarios import CASES
from lab.shared import shared, single_target

from .cli import _recheck, show
from .evidence import make_pin
from .install import install
from .notes import Book, compose, deliver, recorder, report

SAMPLE_TEST = "test_change.Change.test_requirement"


def choose_mode(mode):
    print("\nThe baseline check is running. Choose within 20 seconds.")
    print(
        "Enter to send the note  ·  i ignored  ·  l late  ·  w weak test  ·  q quit  › ",
        end="",
        flush=True,
    )
    if not select.select([sys.stdin], [], [], 20)[0]:
        print("\nTime is up.")
        return None
    answer = sys.stdin.readline()
    if not answer:
        return None
    return {"": mode, "i": "ignore", "l": "late", "w": "weak"}.get(answer.strip())


def prepare(script, row, entry):
    # The fixture recognizes a predefined instruction in user content. Never
    # run arbitrary model input as a shell command, even in this local demo.
    script.proof_request = compose(row, entry)
    script.proof_command = recorder(
        entry,
        row["id"],
        SAMPLE_TEST,
        ["subject.py"],
        root=Path(row["root"]),
        thread=row["binding"]["thread"],
    )


def demo(entry, name, auto, mode):
    case = CASES[name]
    if not shutil.which("codex"):
        raise ValueError(
            "This demo requires a local Codex CLI. See the README for the standalone skill."
        )
    goal = "Add JSON Lines support" if name == "import" else "List files and byte sizes recursively"
    print("ContextPins    /    Local demo")
    print("Real Codex runtime, scripted model. Temporary files, no account.")
    print(f"\nOriginal goal   {goal}\nLate context    {case.note}")
    with tempfile.TemporaryDirectory(prefix="pins-") as directory:
        root = Path(directory).resolve()
        work = root / "work"
        script = Script(case, work, fault=mode)
        with Fixture(script) as server, shared(root, server.url) as owner:
            case.setup(work)
            entry = install(work / "bin", entry)
            owner.start(case.prompt)
            step = work / "progress"
            wait_until(
                lambda: step.is_file() and step.read_text() == "start\n", label="gated test start"
            )
            target = single_target(owner)
            print(
                f"\n1   Running the baseline check  ·  Codex {owner.info['userAgent'].split('/')[1].split()[0]}"
            )
            print(f"    Thread …{owner.thread[-8:]}   Turn …{owner.turn[-8:]}")
            if not auto:
                mode = choose_mode(mode)
                if mode is None:
                    (work / "release").touch()
                    owner.finish("late")
                    print("Demo cancelled. The check finished without a note.")
                    return 0
                script.fault = mode
            if step.read_text() != "start\n" or len(script.calls) != 1:
                raise RuntimeError("The test window ended. No note sent.")
            with Book(root / "state") as book:
                row, _ = book.create(work, target, case.note, make_pin(work, None, []))
                prepare(script, row, entry)
                if mode == "late":
                    (work / "release").touch()
                    metrics = owner.finish(mode)
                    print("    The original turn ended just before send.")
                elif mode == "ignore":
                    print("    This script will ignore the note even if it arrives.")
                elif mode == "weak":
                    print("    This script will pass a sample test while missing an edge case.")
                result = deliver(book, row, entry)
                if mode != "late":
                    if result["state"] != "accepted":
                        raise RuntimeError("The test server did not confirm the intended turn.")
                    print("2   Accepted while the test was running. No evidence yet.", flush=True)
                    (work / "release").touch()
                    metrics = owner.finish(mode)
                else:
                    print("2   Refused locally. No follow-up was started.")
            counts = [call["copies"] for call in script.calls]
            correct = (
                len(counts) == 3
                and counts == ([0, 0, 0] if mode == "late" else [0, 1, 1])
                and all(c["turn"] == owner.turn and c["thread"] == owner.thread for c in script.calls)
            )
            if (
                not correct
                or metrics["turns"] != 1
                or step.read_text() != "start\nend\n"
                or metrics["tool_exits"] != [0, 0]
                or server.errors
            ):
                raise RuntimeError(
                    "Unexpected demo trace. Check the installed Codex version and test logs."
                )
            print(f"    Tool completed once   ·   One turn   ·   {len(script.calls)} model requests")
            print(
                "    No note reached the model."
                if mode == "late"
                else "    The next request had one copy. Later history retained it."
            )
        # Close both the server and the local database before checking evidence.
        with Book(root / "state") as reopened:
            stored = reopened.items(work, row["id"])[0]
            print("\n3   Back at your desk   /   contextpins status")
            summary = report(stored)
            show(summary)
            original, extra = case.holdouts((work / "subject.py").read_bytes())
            print("\n    Separate hidden tests for this demo only")
            print(
                f"    Original goal   {'PASS' if original else 'FAIL'}    Addition   {'PASS' if extra else 'FAIL'}"
            )
            if (
                not original
                or extra != (mode == "pass")
                or summary["check"]["state"] != ("pass" if mode in ("pass", "weak") else "open")
                or summary["delivery"] != ("closed" if mode == "late" else "accepted")
            ):
                raise RuntimeError("Unexpected demo result. No successful verification claimed.")
            if mode == "weak":
                print("    The named test passed on a sample. The independent check failed.")
                print(
                    "    The sample used LF. The old CSV uses CRLF."
                    if name == "import"
                    else "    The sample missed nested .scratch directories."
                )
            action = ""
            if mode == "pass" and not auto:
                action = input(
                    "\nEnter to change a watched file  ·  r to break the addition and recheck  ·  q to finish  › "
                ).strip()
            if mode == "pass" and action in ("", "r"):
                source = work / "subject.py"
                if action == "r":
                    regression = case.solution(False)
                    if name == "import":
                        regression = case.solution(True).replace(" * 100))", " * 10))")
                    source.write_text(regression, encoding="utf-8")
                    if case.holdouts(source.read_bytes()) != (True, False):
                        raise RuntimeError("The demo did not isolate the intended regression.")
                    print("    Made a second edit that breaks the added behavior.")
                else:
                    with source.open("a", encoding="utf-8") as file:
                        file.write("\n# Subsequent edit\n")
                changed = report(stored)["check"]
                if changed["state"] != "stale":
                    raise RuntimeError("The edited source was not detected.")
                print("    STALE   subject.py changed. Rerun the named test.")
                if action == "r":
                    print(f"\n4   Outside Codex   /   contextpins recheck {stored['id'][:8]}")
                    _recheck(reopened, work, stored, demo=True)
                    result = report(stored, reopened.rechecks)
                    if result["local_check"]:
                        if result["check"] != changed or result["local_check"]["state"] != "fail":
                            raise RuntimeError("Unexpected local recheck result.")
                        print("    Original recording   STALE   ·   Local recheck   FAIL")
                        print("    The independent check for the original goal still passed.")
    print("\nDemo removed its temporary project and notes.")
    return 0
