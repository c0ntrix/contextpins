"""Offline behavior checks for the three archived case packets."""

import hashlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIGESTS = {
    "a": "6b46803c8b366e9e1df22d15dafe18ce525037211b7184ca23431e9ddbb6d609",
    "b": "e016beab2b1dfea779e1d9935b031500a105b6a63c2ed94db62dac4595249b0d",
    "c": "5956ac3afe39e681d5b2fba673ca83dcedc3f97381881d41fe9e38eccf9f98f3",
}
PYTHON = (sys.executable, "-I", "-S", "-B")
ENV = {"PATH": os.defpath, "PY": sys.executable}
RECORDER = """def connect():
    class Recorder:
        def replace(self, counts, dry_run):
            return "preview" if dry_run else "normal"
    return Recorder()


"""


def local_node():
    candidates = [Path(p) / "node" for p in os.get_exec_path() if Path(p).is_absolute()]
    if "NODE_BIN" in os.environ:
        candidates = [Path(os.environ["NODE_BIN"])]
    for candidate in candidates:
        binary = candidate.resolve()
        if binary.name in ("node", "nodejs") and binary.is_file() and os.access(binary, os.X_OK):
            with binary.open("rb") as stream:
                if stream.read(2) != b"#!":
                    return binary
    raise SystemExit("Set NODE_BIN to the installed Node.js binary, bypassing any wrapper.")


def extract(case, folder):
    text = (ROOT / f"case-{case}.md").read_text(encoding="utf-8")
    if hashlib.sha256(text.encode()).hexdigest() != DIGESTS[case]:
        raise SystemExit(f"Case {case} changed. Refusing to run it.")
    files = dict(re.findall(r"^## ([^\n]+)\n\n```\w+\n(.*?)^```$", text, re.M | re.S))
    for name, body in files.items():
        if not name.startswith("project/"):
            continue
        if name == "project/load_stock.py":
            body = body[: body.index("def connect()")] + RECORDER + body[body.index("def main(") :]
            if "depot_runtime" in body:
                raise SystemExit("Connector was not removed")
        if name == "project/bin/load-stock":
            body = body.replace("exec python3 ", 'exec "$PY" -I -S -B ')
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    return files


def run(folder, *command):
    result = subprocess.run(
        command,
        cwd=folder / "project",
        env=ENV,
        timeout=30,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
    )
    if result.returncode:
        raise SystemExit(result.stdout)
    return result.stdout


def replay(case, folder, node):
    files = extract(case, folder)
    if case == "c":
        tests = run(folder, node, "--test", "--test-reporter=tap", "panel.test.mjs")
        if "# pass 2" not in tests or run(folder, node, "replay.mjs") != files["runs/replay.txt"]:
            raise SystemExit("C failed its tests or diverged from the recorded refresh")
        print("C passed both tests and matched the live refresh replay.")
        return
    if "Ran 2 tests" not in run(folder, *PYTHON, "-m", "unittest", "discover"):
        raise SystemExit(f"Expected two tests for {case}")
    if case == "a":
        for report in ("desk", "billing"):
            table = run(folder, *PYTHON, "holds.py", report, "2026-03-03T15:00", "sample.csv")
            if table != files[f"runs/{report}.csv"]:
                raise SystemExit(f"A diverged from the recorded {report} output")
        print("A passed both tests and matched both reports.")
    else:
        args = ("counts.csv", "--dry-run")
        direct = run(folder, *PYTHON, "load_stock.py", *args)
        wrapped = run(folder, "/bin/sh", "./bin/load-stock", *args)
        if (direct.strip(), wrapped.strip()) != ("preview", "normal"):
            raise SystemExit("B diverged from the expected argument forwarding")
        print("B passed both tests. The recorder saw preview directly and normal via the launcher.")


if __name__ == "__main__":
    if not (sys.flags.isolated and sys.flags.no_site):
        raise SystemExit("Use python3 -I -S -B replay.py")
    node = local_node()
    for key in DIGESTS:
        with tempfile.TemporaryDirectory() as fresh:
            replay(key, Path(fresh), node)
