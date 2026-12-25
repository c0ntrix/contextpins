"""Optional comparison with an unmodified, separately obtained Task Channel skill."""

import json
import subprocess
from pathlib import Path


def send_channel(owner, text, script, python):
    script = Path(script).resolve(strict=True)
    wheel = next((Path(__file__).resolve().parents[1] / "vendor").glob("websockets-*.whl"))
    boot = """
import runpy, sys
from pathlib import Path
sys.path[:0] = [sys.argv[1], str(Path(sys.argv[2]).parent)]
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
    command = [
        python,
        "-I",
        "-B",
        "-c",
        boot,
        str(wheel),
        str(script),
        "send",
        "--socket",
        str(owner.socket),
        "--thread",
        owner.thread,
        "--mode",
        "steer",
        "--message",
        text,
    ]
    # Explicitly set the endpoint to the single, synthetic server we created.
    proc = subprocess.run(
        command, env=owner.env, cwd=owner.work, capture_output=True, timeout=8, text=True, check=False
    )
    if proc.returncode:
        raise RuntimeError(f"Task Channel failed ({proc.returncode}) in this fixture.")
    reply = json.loads(proc.stdout)
    if reply.get("ok") is not True:
        return False
    ack = reply["result"]
    return (ack.get("threadId"), ack.get("turnId"), ack.get("delivery")) == (
        owner.thread,
        owner.turn,
        "steer",
    )
