"""Command line for user-initiated local notes."""

import argparse
import json
import shlex
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from . import VERSION, evidence, session
from .install import install, install_skill
from .notes import STATES, Book, compose, deliver, home, project_key, report
from .transport import Unavailable


def clean(text):
    return "".join(c if c.isprintable() else "?" for c in str(text))


def stamp(when):
    return datetime.fromtimestamp(when).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def local_name(value):
    """Accept the relative prefix commonly added by shell completion."""
    while value.startswith("./"):
        value = value[2:]
    return value


def target_label(target):
    title = clean(target.title)[:75] or "Untitled task"
    label = session.label_for(target.socket)
    if label:
        title = f"[{label}] {title}"
    return (
        f"{title}  ·  started {stamp(target.started)}\n"
        f"  Thread {target.thread}\n  Turn   {target.turn}\n  Target {target.key}"
    )


def show(item):
    check = item["check"]
    note_id = item["id"][:8]
    print(f"\n{note_id}   {clean(item['note'])}")
    if item["turn"]:
        print(f"  Thread …{item['thread'][-8:]}   Turn …{item['turn'][-8:]}   {stamp(item['created'])}")
    print("  " + STATES[item["delivery"]])
    if item["fixtures"]:
        print("  Pinned input  " + ", ".join(clean(x) for x in item["fixtures"]))
    if item["delivery"] == "draft":
        print(f"  contextpins send {note_id}   ·   contextpins withdraw {note_id}")
    if item["delivery"] in ("closed", "rejected", "draft"):
        return
    print(f"  {check['state'].upper()}   {clean(check['detail'])}")
    if check.get("test"):
        print(f"  {clean(check['test'])}  ({item['selection']})")
    if item["pinned_test"] and item["pinned_test"] != check.get("test"):
        print("  Expected test  " + clean(item["pinned_test"]))
    watches = [x for x in check.get("watches", []) if x not in item["fixtures"]]
    pinned_sources = [x for x in item["pinned_watches"] if x not in item["fixtures"]]
    if watches:
        pinned = pinned_sources == watches
        print(
            "  Watched  "
            + ", ".join(clean(x) for x in watches)
            + ("  (pinned)" if pinned else "  (unpinned)")
        )
    if pinned_sources and pinned_sources != watches:
        print("  Expected files  " + ", ".join(clean(x) for x in pinned_sources))
    if check.get("at"):
        print("  Checked  " + stamp(check["at"]))


def _parser():
    parser = argparse.ArgumentParser(
        prog="contextpins", description="Add one requirement. Check it when you get back."
    )
    parser.add_argument("--version", action="version", version=VERSION)
    commands = parser.add_subparsers(dest="command")
    demo = commands.add_parser("demo", help="try a local gated import with a scripted model")
    demo.add_argument("--auto", action="store_true", help="skip the interactive pauses")
    demo.add_argument("--mode", choices=["pass", "ignore", "late", "weak"], default="pass")
    demo.add_argument("--case", choices=["import", "tree"], default="import")
    commands.add_parser("install", help="build one offline executable").add_argument(
        "directory", type=Path
    )
    add_skill = commands.add_parser("install-skill", help="install the skill in one existing project")
    add_skill.add_argument("project", nargs="?", type=Path, help="defaults to the current directory")
    start = commands.add_parser("codex", help="open the Codex CLI on a dedicated private socket")
    start.add_argument("--label", help="short local name for distinguishing parallel tasks")
    targets = commands.add_parser("targets", help="list eligible active jobs in this directory")
    targets.add_argument("--json", action="store_true")
    note = commands.add_parser("note", help="choose the task before typing an addition")
    note.add_argument("--target", help="the exact key shown by targets")
    note.add_argument(
        "--draft", action="store_true", help="keep locally until explicit send or withdrawal"
    )
    paste = commands.add_parser("paste", help="prepare text for manual native Steer, without sending")
    for p in (targets, note):
        group = p.add_mutually_exclusive_group()
        group.add_argument("--socket", help="path to a private Codex Unix socket you control")
        group.add_argument(
            "--shared", action="store_true", help="look up the existing default local Codex socket"
        )
    for p in (note, paste):
        p.add_argument("--test", help="pin an existing unittest ID, e.g. test_csv.File.test_old")
        p.add_argument(
            "--fixture",
            type=local_name,
            action="append",
            default=[],
            help="pin an existing input file before sending, repeatable",
        )
        p.add_argument(
            "--watch",
            type=local_name,
            action="append",
            default=[],
            help="watch a file after the test, repeatable",
        )
        p.add_argument("message", nargs="?", help="or type after viewing the target")
    status = commands.add_parser("status", help="check local receipts without running tests")
    status.add_argument("id", nargs="?")
    status.add_argument("--json", action="store_true")
    for name, help_text in [
        ("send", "send a local draft to its original turn only"),
        ("withdraw", "delete an unsent local note"),
        ("forget", "erase one local note and its receipt"),
    ]:
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("id")
        if name == "forget":
            cmd.add_argument(
                "--yes", action="store_true", required=True, help="erase the selected item"
            )
    record = commands.add_parser("record", help="run one trusted unittest and save a local result")
    record.add_argument("id")
    record.add_argument("test")
    record.add_argument("--watch", type=local_name, action="append", required=True)
    record.add_argument("--expect-thread", help="require the selected Codex thread")
    record.add_argument("--project-key", help="require the original project directory")
    record.add_argument("--test-sha256", help="require the original pinned test file")
    record.add_argument(
        "--fixture-check",
        action="append",
        default=[],
        help="require an original input, in SHA256:path form",
    )
    return parser


def _choose(targets, key):
    if not targets:
        raise ValueError(
            "No eligible running task here. For an existing private client, use native Steer "
            "or contextpins paste. For a new session, use contextpins codex."
        )
    if key is not None:
        found = [t for t in targets if t.key == key]
        if len(found) != 1:
            raise ValueError("This target has changed or ended. Nothing sent.")
        return found[0]
    if not sys.stdin.isatty():
        raise ValueError("Non-interactive sends require --target from contextpins targets.")
    if len(targets) == 1:
        return targets[0]
    for i, t in enumerate(targets, 1):
        print(f"[{i}] {target_label(t)}")
    n = input("Choose the matching thread number, or press Enter to cancel › ").strip()
    if n not in [str(i) for i in range(1, len(targets) + 1)]:
        raise ValueError("No valid selection. Nothing sent.")
    return targets[int(n) - 1]


def _send(book, row, entry):
    try:
        row = deliver(book, row, entry)
    except Unavailable:
        current = book.items(Path(row["root"]), row["id"])[0]
        show(report(current))
        raise
    show(report(row))
    return 0 if row["state"] == "accepted" else 2


def run(args, entry):
    root = Path.cwd().resolve()
    cmd = args.command
    if cmd == "install":
        target = install(args.directory.expanduser().absolute(), entry)
        print(f"Installed {clean(target)}\nTry the demo with {shlex.quote(clean(target))} demo")
        return 0
    if cmd == "install-skill":
        project = args.project.expanduser().resolve(strict=True) if args.project else root
        if not project.is_dir():
            raise ValueError("Choose an existing project directory.")
        print("Installed " + clean(install_skill(project, entry)))
        return 0
    if cmd == "demo":
        from .demo import demo

        return demo(entry, args.case, args.auto or not sys.stdin.isatty(), args.mode)
    if cmd == "codex":
        return session.start(root, args.label)
    if cmd == "record":
        if args.project_key is not None and args.project_key != project_key(root, args.id):
            raise ValueError("This command belongs to another project directory. No test ran.")
        fixtures = {}
        for value in args.fixture_check:
            digest, sep, path = value.partition(":")
            if not sep or not path or path in fixtures:
                raise ValueError("Use one SHA256:path per fixture.")
            fixtures[path] = digest
        result = evidence.record(
            root,
            args.id,
            args.test,
            args.watch,
            expected_thread=args.expect_thread,
            expected_sha256=args.test_sha256,
            expected_fixtures=fixtures,
        )
        print("Test run ", result["state"].upper(), clean(args.test), result["detail"])
        print("Use contextpins status to check the note and watched files.")
        return 0 if result["state"] == "pass" else 1
    if cmd in ("targets", "note"):
        skipped = []
        candidates = session.discover(root, args.socket, args.shared, skipped=skipped)
        if skipped:
            print(
                f"Skipped {len(skipped)} unavailable session(s). The list may be incomplete.",
                file=sys.stderr,
            )
            if cmd == "note" and args.target is None:
                raise ValueError("Check contextpins targets and specify --target before sending.")
        if cmd == "targets":
            if args.json:
                print(
                    json.dumps(
                        [
                            dict(
                                target=t.key,
                                thread=t.thread,
                                turn=t.turn,
                                started=t.started,
                                label=session.label_for(t.socket),
                            )
                            for t in candidates
                        ]
                    )
                )
            else:
                print(f"{clean(root)}   ·   {len(candidates)} eligible running task(s)")
                for t in candidates:
                    print(target_label(t))
            return 0
    if cmd in ("note", "paste"):
        manual = cmd == "paste"
        target = None if manual else _choose(candidates, args.target)
        print("Project  " + clean(root))
        if manual:
            print("Manual paste only. You choose the thread. Check that the turn is still active.")
        else:
            print(target_label(target))
            print("Context only. Use Codex Stop for urgent interruption.")
        if args.message is not None and not manual and not args.target:
            raise ValueError(
                "For an inline message use --target, or run note and type after selection."
            )
        if args.test:
            evidence.check_definition(root, args.test)
        pin = evidence.make_pin(root, args.test, args.watch, args.fixture)
        text = args.message if args.message is not None else input("Context › ")
        with Book() as book:
            row, new = book.create(root, target, text, pin)
            if manual:
                print(
                    f"\n{row['id'][:8]}   Copy the text below into native Steer. No automatic delivery.\n"
                )
                print(compose(row, entry))
                return 0
            if not new:
                print("Identical note already exists. No duplicate sent.")
            if args.draft or not new:
                show(report(row))
                return 0 if row["state"] == ("draft" if args.draft else "accepted") else 2
            return _send(book, row, entry)
    if cmd == "status" and not (home() / "notes.sqlite3").exists():
        if args.id is not None:
            raise ValueError("No matching note in this project.")
        print("[]" if args.json else f"{clean(root)}   ·   0 local note(s)")
        return 0
    with Book() as book:
        rows = book.items(root, args.id)
        if cmd == "status":
            items = [report(row) for row in rows]
            if args.json:
                print(json.dumps(items))
            else:
                print(f"{clean(root)}   ·   {len(rows)} local note(s)")
                for item in items:
                    show(item)
                if any(i["check"]["state"] == "pass" for i in items):
                    print("\nPASS means one test passed. Review its assertions and the watched files.")
            return 0
        row = rows[0]
        if cmd == "send":
            if row["state"] != "draft":
                show(report(row))
                raise ValueError("This note cannot be sent again.")
            return _send(book, row, entry)
        retained = book.discard(row, purge=cmd == "forget")
        print("Local note removed. Existing Codex messages are unchanged.")
        if cmd == "forget":
            print("This clears duplicate protection. A later test could create a new receipt.")
        if retained:
            print(
                "Could not safely remove the receipt. Inspect .contextpins manually.", file=sys.stderr
            )
            return 2
        return 0


def main():
    parser = _parser()
    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return 0
    try:
        return run(args, Path(sys.argv[0]).resolve())
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled. Check contextpins status before any further action.", file=sys.stderr)
        return 130
    except FileExistsError as exc:
        print("Already exists. Left untouched  " + clean(exc.filename), file=sys.stderr)
        return 2
    except (Unavailable, ValueError, OSError, sqlite3.Error, TimeoutError, RuntimeError) as exc:
        print("ContextPins  " + clean(exc), file=sys.stderr)
        return 2
