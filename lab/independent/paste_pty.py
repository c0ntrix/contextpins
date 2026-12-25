#!/usr/bin/env python3
"""Check manual paste from an installed ContextPins into an ordinary, running Codex TUI."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tui_probe as fixture  # noqa: E402

GOAL = "Add JSON Lines support to the importer."
NOTE = "Keep archive-2019.csv working too. 7,25 should import as 725 cents."
CSV = "archive-2019.csv"
DATA = b'amount\n"7,25"\n'
CASES = ("once", "duplicate", "late")


class PasteTrial(fixture.Trial):
    def execute(self):
        (self.work / CSV).write_bytes(DATA)
        return self.execute_tui([self.codex, "--no-daemon", "--no-alt-screen", "--strict-config", GOAL])

    def helper(self, *args, line=""):
        return subprocess.run(
            [self.executable, *args],
            cwd=self.work,
            env=self.env,
            input=line,
            capture_output=True,
            text=True,
            timeout=4,
            check=True,
        ).stdout

    def manual(self):
        rows = json.loads(self.helper("status", "--json"))
        if len(rows) != 1:
            return False
        row = rows[0]
        return (
            row["delivery"] == "manual"
            and row["thread"] is None
            and row["turn"] is None
            and row["note"] == NOTE
            and " record " + row["id"] + " TEST_ID " in self.block
            and row["fixtures"] == [CSV]
            and row["check"]["state"] == "open"
            and row["local_check"] is None
        )

    def completed(self):
        return sum(e["type"] == "task_complete" for e in fixture.rollout(self.root)[1])

    def exercise(self):
        self.pump(10, lambda: (self.work / "gate").exists())
        self.gated = self.ms()
        self.pump((0.07, 0.27, 0.55)[(self.run - 1) % 3])
        self.begin = self.ms()
        output = self.helper("paste", "--fixture", CSV, line=NOTE + "\n")
        _, sep, block = output.partition(
            "Copy the text below into native Steer. No automatic delivery.\n\n"
        )
        lines = block.splitlines()
        if not sep or len(lines) != 4 or lines[1] != NOTE or not lines[0].startswith(fixture.BODY):
            raise ValueError("unexpected manual output")
        if "--fixture-check=" + hashlib.sha256(DATA).hexdigest() + ":" + CSV not in lines[3]:
            raise ValueError("fixture not pinned")
        # Treat the command on line four as opaque text. Never evaluate or execute it.
        self.block = "\n".join(lines)
        self.before = self.manual()
        self.first_done = None
        if self.case == "late":
            self.pastes.append(self.ms())
            os.write(self.fd, b"\x1b[200~" + self.block.encode() + b"\x1b[201~")
            self.pump(0.12)
            self.release()
            self.pump(6, self.completed)
            self.first_done = self.ms()
            self.pump(0.15)
            self.keys.append(self.ms())
            os.write(self.fd, b"\r")
        else:
            self.send(self.block)
            if self.case == "duplicate":
                self.pump(0.15)
                self.send(self.block)
            self.pump((0.78, 0.41, 0.12)[(self.run - 1) % 3])
            self.release()
        self.pump(6, lambda: self.completed() >= 1 + (self.case == "late"))
        self.pump(0.25)

    def report(self):
        row = super().report()
        row.pop("labels")
        row["errors"].extend(fixture.differences(row))

        def exact(text):
            # The fixture exposes one row per content part. Require a whole,
            # distinct user item with precisely this text, without extra parts.
            counts = []
            for _, items in self.requests:
                parts = {}
                for role, mid, body in items:
                    if role == "user" and mid is not None:
                        parts.setdefault(mid, []).append(body)
                counts.append(sum(bodies == [text] for bodies in parts.values()))
            return counts

        ids = [
            mid
            for _, items in self.requests
            for role, mid, body in items
            if role == "user" and body == self.block
        ]
        row.update(
            prepare_ms=self.begin,
            first_done_before_enter_ms=self.first_done,
            manual_before=self.before,
            manual_after=self.manual(),
            original_goal=exact(GOAL),
            exact_paste=exact(self.block),
            exact_user_items=len(set(ids)),
            full_other=sum(
                t.count(self.block) for _, items in self.requests for r, _, t in items if r != "user"
            ),
        )
        expected = dict(
            manual_before=True,
            manual_after=True,
            title_calls=1,
            title_body_hits=0,
            original_goal=[1] * len(self.requests),
            exact_paste=row["user_hits"],
            exact_user_items=1 + int(self.case == "duplicate"),
            full_other=0,
        )
        self.errors.extend("unexpected " + k for k, v in expected.items() if row[k] != v)
        if None in ids:
            self.errors.append("missing user item ID")
        if len(self.requests) != 2 + int(self.case == "late"):
            self.errors.append("request count")
            return row
        if not self.gated < self.begin < self.pastes[0] < self.released <= self.requests[1][0]:
            self.errors.append("preparation timing")
        if self.case == "late":
            if not self.requests[1][0] <= self.first_done < self.keys[0] <= self.requests[2][0]:
                self.errors.append("late timing")
        elif not all(p < k < self.released for p, k in zip(self.pastes, self.keys)):
            self.errors.append("submission timing")
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contextpins", required=True, type=Path, help="installed executable")
    parser.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--scratch", type=Path)
    args = parser.parse_args()
    codex = shutil.which("codex")
    if not codex or args.repeat < 1 or not args.contextpins.is_file():
        parser.error("Provide codex on PATH, an installed ContextPins and a positive repeat count")
    executable = args.contextpins.resolve()
    fixture.NOTE, fixture.BODY = NOTE, "Additional context."
    with tempfile.TemporaryDirectory(dir=args.scratch) as tmp:
        path = Path(tmp).resolve()
        version = subprocess.check_output(
            [codex, "--version"], env=fixture.make_env(path), cwd=path, text=True, timeout=5
        ).strip()
    failed = False
    for run in range(1, args.repeat + 1):
        for case in args.cases:
            with tempfile.TemporaryDirectory(dir=args.scratch) as tmp:
                trial = PasteTrial(Path(tmp).resolve(), case, run, codex)
                trial.executable = executable
                try:
                    row = trial.execute()
                except Exception as exc:
                    row = dict(case=case, run=run, errors=[type(exc).__name__])
                finally:
                    trial.server.server_close()
                print(json.dumps(dict(version=version, **row)), flush=True)
                failed |= bool(row["errors"])
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
