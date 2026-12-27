"""Command line for user-initiated local notes."""

import argparse
import json
import os
import select
import shlex
import sqlite3
import sys
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path

from . import VERSION, evidence, inbox, session
from .evidence import display_name, display_names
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
    return (
        f"Job [{label or '—'}]   {title}  ·  started {stamp(target.started)}\n"
        f"  Thread {target.thread}\n  Turn   {target.turn}\n  Target {target.key}"
    )


def show(item, *, job="", digits=8):
    check = item["check"]
    local = item.get("local_check")
    note_id = item["id"][:digits]
    prefix = f"Job {job}  ·  " if item["turn"] and job else ""
    print(f"\n{note_id}   {prefix}{clean(item['note'])}")
    if item["turn"]:
        print(f"  Thread …{item['thread'][-8:]}   Turn …{item['turn'][-8:]}   {stamp(item['created'])}")
    print("  " + STATES[item["delivery"]])
    if item["fixtures"]:
        print("  Pinned input  " + display_names(item["fixtures"]))
    if item["delivery"] == "draft":
        print(f"  contextpins send {note_id}   ·   contextpins withdraw {note_id}")
    if item["delivery"] in ("closed", "rejected", "draft"):
        return
    if local:
        print("  Original recording")
    print(f"  {check['state'].upper()}   {clean(check['detail'])}")
    if check.get("test"):
        print(f"  {display_name(check['test'])}  ({item['selection']})")
    if item["pinned_test"] and item["pinned_test"] != check.get("test"):
        print("  Expected test  " + display_name(item["pinned_test"]))
    watches = [x for x in check.get("watches", []) if x not in item["fixtures"]]
    pinned_sources = [x for x in item["pinned_watches"] if x not in item["fixtures"]]
    for pinned, label in ((True, "pinned"), (False, "unpinned")):
        group = [x for x in watches if (x in pinned_sources) == pinned]
        if group:
            print("  Watched  " + display_names(group) + f"  ({label})")
    missing = [x for x in pinned_sources if x not in watches]
    if missing:
        print("  Missing watches  " + display_names(missing))
    if check.get("at"):
        print("  Checked  " + stamp(check["at"]))
    if local:
        print("  Local recheck" + ("  " + stamp(local["at"]) if local.get("at") else ""))
        print(f"  {local['state'].upper()}   {clean(local['detail'])}")
        if local.get("test"):
            print("  " + display_name(local["test"]))
            print("  Files  " + display_names(local["watches"]))


def show_notes(rows, items, *, digits=8):
    """Keep delivery and both kinds of evidence visible across parallel tasks."""
    while digits < 36 and len({i["id"][:digits] for i in items}) < len(items):
        digits += 1
    table = [("Note ID", "Job", "Delivery", "Recorded", "Local recheck")]
    for row, item in zip(rows, items):
        binding = row["binding"]
        label = session.label_for(binding["socket"]) if binding else None
        job = f"[{label}]" if label else "…" + item["thread"][-8:] if binding else "—"
        show(item, job=job, digits=digits)
        delivery = item["delivery"]
        original = (
            "—" if delivery in ("draft", "closed", "rejected") else item["check"]["state"].upper()
        )
        local = (item["local_check"] or {}).get("state", "—").upper()
        table.append((item["id"][:digits], job, delivery, original, local))
    if len(items) > 1:
        print()
        widths = [max(map(len, column)) for column in zip(*table)]
        for line in table:
            print("  ".join(cell.ljust(width) for cell, width in zip(line, widths)).rstrip())
        print("Use contextpins status ID for one note.")


def _parser():
    parser = argparse.ArgumentParser(
        prog="contextpins",
        description=(
            "Leave a fact for a running Codex task. Run contextpins in a second terminal "
            "in your task folder, or use contextpins --window on macOS."
        ),
        epilog="See active tasks and note status with contextpins --list.",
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
    recheck = commands.add_parser(
        "recheck", help="review and rerun a recorded test locally, with confirmation"
    )
    recheck.add_argument("id", help="short note ID from status")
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


def _prompt(prompt):
    """Keep each terminal response on one line, including pasted text."""
    try:
        terminal = os.isatty(sys.stdin.fileno())
    except (AttributeError, OSError):
        terminal = False  # File-like streams without a descriptor.
    if not terminal:
        return input(prompt)

    import termios

    try:
        with redirect_stdout(inbox._prompt_output()), inbox._terminal() as fd:
            print(prompt, flush=True)
            line = inbox._draft(fd, choosing=True, limit=4096)
            # Older terminals can send a paste as consecutive lines of keystrokes.
            if select.select([fd], [], [], 0.1)[0]:
                raise ValueError("Enter one line at a time.")
            return line
    except termios.error:
        raise ValueError("The terminal stopped responding.") from None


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
    output = inbox._prompt_output()
    for i, t in enumerate(targets, 1):
        print(f"[{i}] {target_label(t)}", file=output)
    n = _prompt("Choose the matching thread number, or press Enter to cancel › ").strip()
    if n not in [str(i) for i in range(1, len(targets) + 1)]:
        raise ValueError("No valid selection. Nothing sent.")
    return targets[int(n) - 1]


def _send(book, row, entry):
    try:
        row = deliver(book, row, entry)
    except Unavailable:
        current = book.items(Path(row["root"]), row["id"])[0]
        show(report(current), digits=len(book.short_id(current)))
        raise
    show(report(row), digits=len(book.short_id(row)))
    return 0 if row["state"] == "accepted" else 2


def _recheck(book, root, row, *, demo=False):
    if row["state"] not in ("manual", "accepted", "unknown"):
        raise ValueError("No recorded test for this delivery state.")
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Run recheck in an interactive terminal to review the test first.")
    uid = row["id"]
    args = (
        root,
        uid,
        row["pin"],
        (row["binding"] or {}).get("thread"),
        row["attempted"] or row["created"],
        book.rechecks,
    )
    plan = evidence.recheck_plan(*args)
    pin = plan.pin
    print("Project  " + display_name(root))
    print(f"Note     {book.short_id(row)}   " + clean(row["text"]))
    print("Test     " + display_name(pin["test"]))
    path, line, _ = plan.location
    print(f"Source   {display_name(path)}:{line}")
    for name in pin["watches"]:
        print("Watch    " + display_name(name))
    for name in pin["fixtures"]:
        print("Input    " + display_name(name))
    print("This runs project code with your permissions and saves a separate local result.")
    print("Delivery and the original recording stay unchanged. No message will be sent.")
    confirm = "Run this trusted test? [y/N] "
    answer = "v" if demo else _prompt("Type v to view the method. " + confirm).strip().lower()
    if answer == "v":
        print("Method only. Imports, setup and other project code can also run.")
        for text in evidence.preview_lines(root, plan):
            print(clean(text))
        answer = _prompt(confirm).strip().lower()
    if answer not in ("y", "yes"):
        print("Cancelled. No test ran.")
        return 0
    # Creating the store takes an exclusive lock on its parent. Do this before
    # taking a shared lock on that same directory to guard against deletion.
    evidence.initialize_receipts(book.rechecks)
    with book.guard(), evidence.reserve_recheck(root, uid):
        if book.items(root, uid) != [row] or evidence.recheck_plan(*args) != plan:
            raise ValueError("The note, test or files changed during review. No test ran.")
        result = evidence.record(
            root,
            uid,
            pin["test"],
            pin["watches"],
            expected_sha256=pin["test_sha256"],
            expected_fixtures=pin["fixtures"],
            recheck=plan,
        )
    print("Local recheck ", result["state"].upper(), clean(result["detail"]))
    if not demo:
        print("Use contextpins status " + book.short_id(row) + " to see both results.")
    return 0 if result["state"] == "pass" else 1


def run(args, entry):
    root = Path.cwd().resolve()
    cmd = args.command
    if cmd == "install":
        target = install(args.directory.expanduser().absolute(), entry)
        print(f"Installed {clean(target)}\nIn the task folder, run {shlex.quote(clean(target))} --list")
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
        if len(args.id) != 36:
            raise ValueError(
                "record needs the full ID. For an existing test use contextpins recheck ID."
            )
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
        print("Test run ", result["state"].upper(), display_name(args.test), result["detail"])
        print("This is a test result only. Use contextpins status to verify the note and files.")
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
                print(f"{display_name(root)}   ·   {len(candidates)} eligible running task(s)")
                for t in candidates:
                    print(target_label(t))
            return 0
    if cmd in ("note", "paste"):
        manual = cmd == "paste"
        target = None if manual else _choose(candidates, args.target)
        with redirect_stdout(inbox._prompt_output() if args.message is None else sys.stdout):
            print("Project  " + display_name(root))
            if manual:
                print("Manual paste only. You choose the thread. Check that the turn is still active.")
                print(
                    "Each paste command creates a new note. Keep the ID and submit the text only once."
                )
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
        text = args.message if args.message is not None else _prompt("Context › ")
        with Book() as book:
            row, new = book.create(root, target, text, pin)
            if manual:
                print(
                    f"\n{book.short_id(row)}   Copy the text below into native Steer. No automatic delivery.\n"
                )
                print(compose(row, entry))
                return 0
            if not new:
                print("Identical note already exists. No duplicate sent.")
            if args.draft or not new:
                show(report(row), digits=len(book.short_id(row)))
                return 0 if row["state"] == ("draft" if args.draft else "accepted") else 2
            return _send(book, row, entry)
    if cmd in ("status", "recheck") and not (home() / "notes.sqlite3").exists():
        if args.id is not None:
            raise ValueError("No matching note in this project.")
        print("[]" if args.json else f"{display_name(root)}   ·   0 local note(s)")
        return 0
    with Book() as book:
        rows = book.items(root, args.id)
        if cmd == "status":
            items = [report(row, book.rechecks) for row in rows]
            if args.json:
                print(json.dumps(items))
            else:
                print(f"{display_name(root)}   ·   {len(rows)} local note(s)")
                show_notes(rows, items, digits=max(8, len(args.id or "")))
                if any(
                    c and c["state"] == "pass" for i in items for c in (i["check"], i["local_check"])
                ):
                    print("\nPASS means one test passed. Review its assertions and the watched files.")
                if any((i["local_check"] or i["check"])["state"] == "stale" for i in items):
                    print(
                        "If only the implementation changed, run contextpins recheck ID to review the test."
                    )
            return 0
        row = rows[0]
        if cmd == "recheck":
            return _recheck(book, root, row)
        if cmd == "send":
            if row["state"] != "draft":
                show(report(row), digits=len(book.short_id(row)))
                raise ValueError("This note cannot be sent again.")
            return _send(book, row, entry)
        retained = book.discard(row, purge=cmd == "forget")
        print("Local note removed. Existing Codex messages are unchanged.")
        if cmd == "forget":
            if row["binding"]:
                print("This clears duplicate protection for this note.")
            print("A later test could create a new receipt.")
        if retained:
            print(
                "Could not remove a receipt safely. Inspect .contextpins and local rechecks manually.",
                file=sys.stderr,
            )
            return 2
        return 0


def main():
    argv = sys.argv[1:]
    if not argv or argv[0] == "pin" or (argv[0].startswith("-") and argv[0] != "--help-all"):
        return inbox.main(full=True)
    parser = _parser()
    args = parser.parse_args(["--help"] if argv[0] == "--help-all" else argv)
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
