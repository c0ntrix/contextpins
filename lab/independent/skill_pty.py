#!/usr/bin/env python3
"""Measure automatic expansion of the shipped project skill in Codex's interactive composer."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tui_probe as fixture  # noqa: E402

PROJECT = Path(fixture.__file__).resolve().parents[2]
SOURCE = PROJECT / "skills/contextpins"
BODY = (SOURCE / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[2].strip()
CASES = (
    "plain",
    "first-typed",
    "first-picked",
    "enter-typed",
    "enter-picked",
    "tab-typed",
    "tab-picked",
    "repeat-typed",
)


class SkillTrial(fixture.Trial):
    def execute(self):
        subprocess.run(
            [sys.executable, "-IB", str(PROJECT / "run"), "install-skill"],
            env=self.env,
            cwd=self.work,
            capture_output=True,
            timeout=5,
            check=True,
        )
        self.folder = self.work / ".agents/skills/contextpins"
        for name in ("SKILL.md", "agents/openai.yaml"):
            if (self.folder / name).read_bytes() != (SOURCE / name).read_bytes():
                raise ValueError("installed skill mismatch")
        # Reuse the fixture’s normal Enter/Tab submissions and delivery checks.
        self.scenario = self.case
        self.case = "enter"
        return self.execute_tui([self.codex, "--no-daemon", "--no-alt-screen", "--strict-config"])

    def mention(self):
        for byte in b"$contextpins":
            os.write(self.fd, bytes([byte]))
            self.pump(0.06)
        self.pump(0.15)
        os.write(self.fd, b"\r" if self.scenario.endswith("-picked") else b" ")
        self.pump(0.18)

    def exercise(self):
        when = self.scenario.split("-")[0]
        self.pump(1.4)  # let the empty interactive composer initialize
        if when in ("first", "repeat"):
            self.mention()
        self.send(fixture.BASE)
        self.first_ms = self.keys.pop()
        self.pastes.clear()
        self.pump(8, lambda: (self.work / "gate").exists())
        self.gated = self.ms()
        self.pump((0.07, 0.27, 0.55)[(self.run - 1) % 3])
        if when in ("enter", "tab", "repeat"):
            self.mention()
        self.case = "tab" if when == "tab" else "enter"
        self.send(fixture.NOTE)
        self.pump((0.78, 0.41, 0.12)[(self.run - 1) % 3])
        self.release()
        self.pump(1.1)

    def report(self):
        result = super().report()
        result["errors"].extend(fixture.differences(result))
        usage = self.root / "cfg/mention_usage.json"
        path = str(self.folder / "SKILL.md")

        def counts(text, role):
            return [sum(t.count(text) for r, _, t in items if r == role) for _, items in self.requests]

        skill_ids = {
            mid for _, items in self.requests for r, mid, t in items if r == "user" and BODY in t
        }
        result.update(
            case=self.scenario,
            first_ms=self.first_ms,
            picked=usage.exists() and path in usage.read_text(encoding="utf-8"),
            base=counts(fixture.BASE, "user"),
            catalog=counts("contextpins/SKILL.md", "developer"),
            mentions=counts("$contextpins", "user"),
            body=counts(BODY, "user"),
            skill_tags=counts("<skill>\n<name>contextpins</name>", "user"),
            body_ids=len(skill_ids),
            body_other=sum(
                t.count(BODY) for _, items in self.requests for r, _, t in items if r != "user"
            ),
        )
        first = self.scenario.startswith(("first-", "repeat-"))
        queued = self.case == "tab"
        loaded = [1, 1] if first else [0, 0, 1] if queued else [0, 0]
        literal = {"plain": [0, 0], "repeat-typed": [1, 2]}.get(
            self.scenario, [1, 1] if first else result["user_hits"]
        )
        expected = dict(
            picked=self.scenario.endswith("-picked"),
            body=loaded,
            body_ids=max(loaded),
            body_other=0,
            skill_tags=loaded,
            title_body_hits=int(first),
            title_calls=1,
            mentions=literal,
            base=[1] * len(loaded),
            catalog=[1] * len(loaded),
        )
        result["errors"].extend("unexpected " + k for k, v in expected.items() if result[k] != v)
        if None in skill_ids:
            result["errors"].append("missing skill item ID")
        if not self.first_ms < self.gated <= self.pastes[0] < self.keys[0] < self.released:
            result["errors"].append("prompt timing")
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--scratch", type=Path)
    args = parser.parse_args()
    codex = shutil.which("codex")
    if not codex or args.repeat < 1:
        parser.error("Provide codex on PATH and a positive repeat count")
    fixture.BODY = BODY  # count the real instructions in auxiliary title requests, too
    with tempfile.TemporaryDirectory(dir=args.scratch) as tmp:
        path = Path(tmp).resolve()
        version = subprocess.check_output(
            [codex, "--version"], env=fixture.make_env(path), cwd=path, text=True, timeout=5
        ).strip()
    failed = False
    for run in range(1, args.repeat + 1):
        for case in args.cases:
            with tempfile.TemporaryDirectory(dir=args.scratch) as tmp:
                trial = SkillTrial(Path(tmp).resolve(), case, run, codex)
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
