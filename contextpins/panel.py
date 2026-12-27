"""Optional macOS input from a fixed project action. Drafts never become arguments."""

import json
import subprocess
import sys
import time
from importlib import resources


def _show(root, active, **extra):
    if sys.platform != "darwin":
        raise ValueError("The note window needs macOS. Run contextpins in a terminal instead.")
    from .inbox import _project_label

    project = _project_label(root)
    tasks = []
    for row in active:
        stamp = time.strftime("%m-%d %H:%M", time.localtime(row["started"]))
        label = f"Chat …{row['suffix']}    ·    {stamp}"
        if len(active) > 1:
            label += f"    ·    {row['code']}"
        tasks.append({"label": label})

    program = resources.files(__package__).joinpath("panel.js").read_text(encoding="utf-8")
    result = subprocess.run(
        ["/usr/bin/osascript", "-l", "JavaScript", "-e", program],
        input=json.dumps({"project": project, "tasks": tasks, **extra}),
        capture_output=True,
        encoding="utf-8",
    )
    if result.returncode:
        raise ValueError("The note window closed unexpectedly. Nothing sent.")
    return result.stdout


def recover(root, target, text, reason, *, confirmed=True):
    """Offer a draft for manual copying. Never retarget or resubmit it."""
    _show(root, [target], draft=text, reason=reason, confirmed=confirmed)


def compose(root, active, *, confirm_chat=False, revise=None, reason=None):
    from .inbox import CHAT_HEADER_BYTES, MAX_NOTE

    reply = _show(
        root,
        active,
        maxBytes=MAX_NOTE,
        headerBytes=CHAT_HEADER_BYTES if confirm_chat else 0,
        revise=revise,
        reason=reason,
    )
    try:
        answer = json.loads(reply)
        if answer is None:
            return None
        index = answer["index"]
        if type(index) is int and 0 <= index < len(active) and isinstance(answer["text"], str):
            return active[index], answer["text"]
    except (ValueError, KeyError, TypeError):
        pass
    raise ValueError("The note window returned an invalid choice. Nothing sent.")
