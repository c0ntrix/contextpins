"""Drive the installed interactive demo with a private PTY, home and temp directory."""

import json
import os
import select
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lab.independent.product_pty import Terminal  # noqa: E402


def walk(entry, case, choice):
    with tempfile.TemporaryDirectory(prefix="demo-test-") as name:
        temp = Path(name).resolve()
        target = temp / "my tools" / "contextpins"
        target.parent.mkdir()
        shutil.copy2(entry, target)
        home = temp / "home"
        home.mkdir()
        env = dict(
            HOME=str(home),
            CODEX_HOME=str(home / "profile"),
            CONTEXTPINS_HOME=str(home / "state"),
            TMPDIR=str(temp),
            PATH=os.environ["PATH"],
            LANG="en_US.UTF-8",
            TERM="xterm",
        )
        terminal = Terminal([str(target), "demo", "--case", case], temp, env)

        def until(test, timeout=15):
            end = time.monotonic() + timeout
            while not test():
                if time.monotonic() > end:
                    raise AssertionError(terminal.plain()[-900:])
                if not terminal.closed and select.select([terminal.fd], [], [], 0.02)[0]:
                    terminal.read()

        try:
            until(lambda: "q quit  › " in terminal.plain())
            (progress,) = temp.glob("pins-*/work/progress")
            assert progress.read_text() == "start\n"
            before = terminal.plain()
            assert "Turn …" in before and "Thread …" in before and "Accepted while" not in before
            if choice != "timeout":
                key = "" if choice in ("enter", "recheck", "decline") else choice
                terminal.send((key + "\r").encode())
            if choice in ("enter", "recheck", "decline"):
                until(lambda: "Enter to change a watched file" in terminal.plain())
                terminal.send(b"\r" if choice == "enter" else b"r\r")
                if choice != "enter":
                    until(lambda: "[y/N]" in terminal.plain())
                    assert (
                        "subject.py" in terminal.plain()
                        and "def test_requirement" in terminal.plain()
                        and "self.assert" in terminal.plain()
                        and "Local recheck   FAIL" not in terminal.plain()
                    )
                    terminal.send(b"y\r" if choice == "recheck" else b"\r")
            until(lambda: terminal.closed, 35)
            until(terminal.exited, 3)
            text = terminal.plain()
            assert terminal.status == 0, text[-900:]
            assert "Use contextpins status" not in text
            if choice in ("q", "timeout", "z"):
                assert "finished without a note" in text and "Accepted while" not in text
            else:
                assert "Tool completed once" in text and "One turn" in text
                expected = {
                    "enter": "STALE   subject.py changed.",
                    "i": "OPEN ",
                    "l": "No follow-up was started.",
                    "w": "independent check failed.",
                    "recheck": "Original recording   STALE   ·   Local recheck   FAIL",
                    "decline": "Cancelled. No test ran.",
                }[choice]
                assert expected in text, text
                assert ("Addition   PASS" in text) == (choice in ("enter", "recheck", "decline"))
            assert not list(temp.glob("pins-*")) and not list(home.iterdir())
            print(
                json.dumps(
                    dict(case=case, choice=choice, in_tool=True, expected_output=True, clean=True)
                ),
                flush=True,
            )
        finally:
            terminal.close()


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Use python3 -IB lab/independent/demo_pty.py /path/to/installed/contextpins")
    for scenario in ("import", "tree"):
        for action in ("recheck", "decline", "enter", "w", "l", "i", "q", "z"):
            walk(sys.argv[1], scenario, action)
    walk(sys.argv[1], "import", "timeout")
