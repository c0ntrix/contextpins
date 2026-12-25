#!/usr/bin/env python3
"""Measure first use of the shipped skill in a new turn of a still-open Codex TUI."""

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
from skill_pty import BODY, PROJECT, SOURCE, SkillTrial, fixture  # noqa: E402

GOAL = "Add JSON Lines support to the importer."
NOTE = "Keep archive-2019.csv working too. 7,25 should import as 725 cents."
ASK = "What happened to my archive request?"
PROMPT = "$contextpins " + ASK
CASES = (
    "pre-typed",
    "during-typed",
    "after-typed",
    "absent-typed",
    "after-paste",
    "after-plain",
    "pre-picker",
    "during-picker",
    "after-picker",
    "after-spaced",
)


class ReturnTrial(SkillTrial):
    def install(self):
        subprocess.run(
            [sys.executable, "-IB", str(PROJECT / "run"), "install-skill"],
            env=self.env,
            cwd=self.work,
            capture_output=True,
            timeout=5,
            check=True,
        )
        for name in ("SKILL.md", "agents/openai.yaml"):
            if (self.folder / name).read_bytes() != (SOURCE / name).read_bytes():
                raise ValueError("installed skill mismatch")
        self.installed = self.ms()

    def execute(self):
        self.when, self.mode = self.case.split("-")
        self.folder = self.work / ".agents/skills/contextpins"
        self.installed = None
        if self.when == "pre":
            self.install()
        self.launch = self.ms()
        return self.execute_tui([self.codex, "--no-daemon", "--no-alt-screen", "--strict-config", GOAL])

    def events(self, kind):
        return [e for e in fixture.rollout(self.root)[1] if e["type"] == kind]

    def exercise(self):
        self.pump(8, lambda: (self.work / "gate").exists())
        self.gated = self.ms()
        self.pump(0.12)
        self.send(NOTE)
        if self.when == "during":
            self.install()
        self.pump(0.35)
        self.release()
        self.pump(6, lambda: self.events("task_complete"))
        self.completed = self.ms()
        if self.when == "after":
            self.install()
        self.pump((0.12, 0.6, 4.0)[(self.run - 1) % 3])
        self.begin = self.ms()
        if self.mode not in ("plain", "paste"):
            # Reuse the same per-character typing and Enter or Space as skill_pty.
            self.scenario = "return-picked" if self.mode in ("picker", "spaced") else "return-typed"
            self.mention()
        if self.mode == "typed":
            for byte in ASK.encode():
                os.write(self.fd, bytes([byte]))
                self.pump(0.06)
            self.pump(0.15)
        self.before = len(self.events("task_started"))
        self.before_requests = len(self.requests)
        if self.mode == "typed":
            self.keys.append(self.ms())
            os.write(self.fd, b"\r")
        else:
            self.send({"paste": PROMPT, "spaced": " " + ASK}.get(self.mode, ASK))
        self.pump(6, lambda: len(self.events("task_complete")) >= 2)
        self.pump(0.25)

    def report(self):
        row = fixture.Trial.report(self)
        turns = [e["turn_id"] for e in self.events("task_started")]
        questions = [
            turns.index(e["turn_id"]) + 1
            for e in self.events("item_completed")
            if e["item"]["type"] == "UserMessage" and ASK in str(e["item"])
        ]

        def counts(text, role="user"):
            return [sum(t.count(text) for r, _, t in items if r == role) for _, items in self.requests]

        usage = self.root / "cfg/mention_usage.json"
        row.update(
            launch_ms=self.launch,
            install_ms=self.installed,
            first_done_ms=self.completed,
            review_begin_ms=self.begin,
            starts_before_submit=self.before,
            requests_before_submit=self.before_requests,
            question_turns=questions,
            picked=usage.exists()
            and str(self.folder / "SKILL.md") in usage.read_text(encoding="utf-8"),
            base=counts(GOAL),
            prior_reply=counts("SCRIPTED_RESULT_2", "assistant"),
            catalog=counts("contextpins/SKILL.md", "developer"),
            question=counts(ASK),
            prompt=counts(PROMPT),
            joined=counts("$contextpins" + ASK),
            body=counts(BODY),
            skill_tags=counts("<skill>\n<name>contextpins</name>"),
            body_other=sum(
                t.count(BODY) for _, items in self.requests for r, _, t in items if r != "user"
            ),
        )
        joined = self.mode == "picker" and self.when != "pre"
        exact = not joined and self.mode != "plain"
        loaded = [0, 0, int(exact and self.when != "absent")]
        expected = dict(
            starts_before_submit=1,
            requests_before_submit=2,
            starts=2,
            complete=2,
            aborted=0,
            gate=["start", "end"],
            tool_codes=[0],
            note_turns=[1],
            question_turns=[2],
            user_hits=[0, 1, 1],
            user_ids=1,
            other_hits=0,
            title_calls=1,
            title_note_hits=0,
            title_body_hits=0,
            base=[1, 1, 1],
            prior_reply=[0, 0, 1],
            question=[0, 0, 1],
            prompt=[0, 0, int(exact)],
            joined=[0, 0, int(joined)],
            body=loaded,
            skill_tags=loaded,
            picked=self.case == "pre-picker",
            body_other=0,
            catalog=[int(self.when == "pre")] * 2 + [int(self.when != "absent")],
        )
        self.errors.extend("unexpected " + k for k, v in expected.items() if row[k] != v)
        if not (self.gated < self.keys[0] < self.released < self.completed < self.begin < self.keys[1]):
            self.errors.append("prompt timing")
        if self.when == "during" and not self.keys[0] < self.installed < self.released:
            self.errors.append("during install timing")
        if self.when == "after" and not self.completed < self.installed < self.begin:
            self.errors.append("after install timing")
        if self.when == "absent" and self.folder.exists():
            self.errors.append("unexpected installation")
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--scratch", type=Path)
    args = parser.parse_args()
    codex = shutil.which("codex")
    if not codex or args.repeat < 1:
        parser.error("Provide codex on PATH and a positive repeat count")
    fixture.NOTE, fixture.BODY = NOTE, BODY
    digest = hashlib.sha256((SOURCE / "SKILL.md").read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(dir=args.scratch) as tmp:
        path = Path(tmp).resolve()
        version = subprocess.check_output(
            [codex, "--version"], env=fixture.make_env(path), cwd=path, text=True, timeout=5
        ).strip()
    failed = False
    for run in range(1, args.repeat + 1):
        for case in args.cases:
            with tempfile.TemporaryDirectory(dir=args.scratch) as tmp:
                trial = ReturnTrial(Path(tmp).resolve(), case, run, codex)
                try:
                    row = trial.execute()
                except Exception as exc:
                    row = dict(case=case, run=run, errors=[type(exc).__name__])
                finally:
                    trial.server.server_close()
                print(json.dumps(dict(version=version, skill_sha256=digest, **row)), flush=True)
                failed |= bool(row["errors"])
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
