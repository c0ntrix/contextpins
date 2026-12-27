# Contributing to ContextPins

A useful bug report includes the operating system, Python and Codex versions, whether the same folder and turn were selected, and the status from `contextpins --list`. Redact identifiers and paths. Leave out transcripts, note bodies, hook input and local databases.

## Run locally

Use a trusted checkout with Python 3.9+ on macOS or Linux.

```sh
python3 -B -m unittest discover
```

The offline tests use temporary state. Keep model access out of them. For the [installed-plugin check](docs/how-it-works.md#tested-versions), use a local Codex CLI in a disposable environment. Only use an account-backed model when you have permission to spend quota.

For a new release, build the note command from the preceding public tag in a disposable directory. Record its SHA-256 in `PREVIOUS_COMMANDS` in [install.py](contextpins/install.py) after checking the source. Exercise `--update` with that helper, an edited copy and the separate full recorder. The default install must leave conflicting files alone.

## Working on delivery

Keep the hook entry point in [inbox.py](contextpins/inbox.py) runnable with Python's isolated mode and standard library. The [plugin installer](contextpins/install.py) packages the note command directly from that inbox. The [full recorder](contextpins/cli.py) uses the same inbox. The [Mac window](contextpins/panel.py) reads its [AppKit code](contextpins/panel.js) from the source checkout or packaged executable.

Verify a change against two concurrent chats, withdrawal, completion during entry, a turn with no tool call and a failed model request. The terminal must never treat an unfinished paste as a shell command. A claim must be atomic, scoped to one turn and never retried automatically.

The [optional test recorder](docs/usage.md) and [project skill](skills/contextpins/SKILL.md) are separate workflows. Keep their existing installations and records working. New runtime dependencies need a clear benefit over the standard library.
