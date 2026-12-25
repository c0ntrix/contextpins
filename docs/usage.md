# Using ContextPins

The skill, manual paste and bound note are independent. Use the smallest one that fits.

## One project, two terminals

In a project you trust, start `contextpins codex` in the first terminal. Submit a task as usual. While the task runs, open the second terminal at the same path.

```sh
contextpins targets
contextpins note
contextpins status
```

For parallel work, `contextpins codex --label invoices` adds a local label to the socket name and the target list. Use a short label without sensitive information. The label is a visual aid. A target includes the exact folder, private server instance, thread, turn and start time. If the task is unnamed, compare its IDs and start time. Cancel with Ctrl+C if uncertain. No task is selected by recency. A target that ends, moves, becomes ineligible or is replaced does not receive a late note. A server rejection or missing reply can still occur after the final check.

If the command needs to run without a terminal, supply the 16-character target key shown by `targets`. Use the real target from the same directory.

```sh
contextpins targets --json
contextpins note --target "$target" 'Keep archive-2019.csv working.'
```

A typed note is a single line of up to 4096 UTF-8 bytes. Prefer the interactive prompt for sensitive project details. Inline text may enter shell history. Keep secrets out of notes and tests.

## Existing sessions

- `contextpins paste` asks for a note, saves it locally, then prints the entire user message. Copy only the text below the instruction. Use the same project folder for the CLI and the coding task. Confirm that the intended turn is still active before you paste it into Steer. The tool never reads or writes your clipboard.
- If you already own a running, compatible local app-server socket, try `contextpins targets --socket "$socket"` and then `contextpins note --socket "$socket"`. Use an absolute path to the socket, without `unix://`. Only use endpoints you trust.
- `--shared` is an opt-in lookup of the existing control socket under CODEX_HOME, defaulting to `~/.codex`. It does not start a daemon. The [existing-session comparison](existing.md) shows the default private stdio control. Desktop and private in-process CLI sessions may expose no compatible endpoint. Do not open network access or change configuration for this.
- If a dedicated server appears unavailable, inspect the original session. Incomplete automatic discovery requires an explicit `--target`. This prevents a different active job from becoming the implicit selection.

## Drafts and tests

```sh
contextpins note --draft
contextpins status
contextpins withdraw ID
```

Use `contextpins send ID` instead of withdrawal to attempt a draft once. Replace ID with the eight-character prefix in status. A prefix must be unique in the current project. A draft can outlive its original turn. Sending it will never start a replacement task. Creating the same automatic note with the same test and file choices in the same turn returns the stored item while it exists. To send a saved draft, use its ID.

To pin a specific test and implementation before typing a note, use an existing test method and project-relative regular files.

```sh
contextpins note --test test_import.Legacy.test_2019 --watch importer.py
```

If the important detail is an existing example, pin the input itself. This is a useful default for compatibility work.

```sh
contextpins note --fixture archive-2019.csv
```

You can combine these options. Use `--test` for a test method defined in a file that already exists. The CLI checks its definition without loading project code. Use `--fixture` for a file whose contents must stay fixed. Both are hashed before submission. Any later change to a fixed input or test file invalidates the pin, including an unrelated edit in that test module. Review the change. Restore the original if appropriate, or make a fresh note describing the deliberately revised criterion. A rerun with the old fingerprint cannot accept a new fixture.

Use `--watch` for implementation files that should be edited as part of the task. These are hashed when the test runs. Repeat either file option as needed. If you omit the test or watches, the generated request asks the agent to choose. Manual `paste` accepts the same options. Keep test, implementation and fixture files distinct.

For `--fixture`, have the test open the actual file in Python and assert what the program does with its contents. A passing test that only uses a sample leaves the item **OPEN** if a pinned input was missed. The isolated test worker looks for a Python [open event](https://docs.python.org/3/library/audit_events.html) in read mode for each pinned path while the single test suite runs, including setup and teardown. It keeps no access log. An import-time read, native library, `os.open`, subprocess or path alias can evade observation. Even an unsuccessful open attempt can emit this event. A test could open the file, discard its contents and pass. Review the actual assertion. The [Python audit hook](https://docs.python.org/3/library/sys.html#sys.addaudithook) lives only inside that disposable worker.

Review the generated instruction before using it. It asks the agent to run a command like

```sh
python3 -I ./bin/contextpins record NOTE_UUID test_import.Legacy.test_2019 --watch=importer.py
```

The actual command includes the full note UUID, the test and file names and a path to your copy. Generated commands carry a project key derived from the canonical folder, its identity and the note UUID. A copied command fails in a different checkout before any test import. A bound send adds an expected thread ID. Each pinned test or input adds its SHA-256 digest. Paths are relative for a tool installed in the project, use "$HOME" for a home installation and may be absolute elsewhere. **The text and command reach your configured model as normal user input.** Codex may decline or require approval. Its sandbox must be able to read the executable and write to the project. Leave an item open when a command is unsuitable. Never loosen permissions to make a receipt appear.

Only run trusted tests. Python's isolated mode reduces import surprises. Tests still execute arbitrary project code with the caller's existing permissions and environment. The runner expects one regular method defined on a Python `unittest.TestCase` in an importable module under the project root. It has a 60-second timeout. There is no dependency installation or automatic test discovery. Skips, expected failures, zero tests and invalid identities cannot give a current pass. A timeout does not ensure every descendant process stopped.

## Reading a result

`contextpins status [ID]` reads the note and its local receipt, checks IDs and hashes, and never starts a test or connects to Codex. Use `--json` for full IDs. Notes are scoped by working directory and filesystem identity. A copied or replaced project does not inherit the original notes.

| Delivery | What is known |
| --- | --- |
| draft | Local only. Send or withdraw it explicitly. |
| manual | Text was prepared. You control where it goes. |
| closed | No eligible matching turn at the final check. No write attempted. |
| rejected | The server refused the selected request. |
| unknown | A send may or may not have reached Codex. Check the original session. No automatic retry. |
| accepted | Codex returned the expected turn ID. It could still lose the note or defer it beyond the next request. |

| Evidence | What is known |
| --- | --- |
| OPEN | No local test result, or the test passed without observed open requests for all pinned inputs. Read the detail. |
| PASS | The named method passed and the test and watched files have matching contents. |
| STALE | The test or a watched file changed, is unavailable or predates the note. Rerun the appropriate check. |
| FAIL | The test failed. |
| SKIPPED | The check was skipped or marked as an expected failure. |
| ERROR / INVALID | The run failed to complete reliably or the record cannot be accepted. Review the detail. |

A record links a note UUID and, for bound sends, a thread. The shell environment lacks a verified turn ID. A later run in the same thread can record a new result. A manual receipt does not verify its thread. Local receipts are editable by processes with the same user permissions. A weak assertion can pass. Dependency changes, environment changes and edits to files outside the watch list are invisible. Reverting a file to its exact recorded bytes restores the hash match.

## Storage and cleanup

- Notes, pins, timestamps and target IDs are stored locally in `~/.local/state/contextpins/notes.sqlite3`. Override the private directory with `CONTEXTPINS_HOME` in both terminals. Use a location outside the project and other Git checkouts, mode 700. Remove notes before moving the project. The database is mode 600 and unencrypted. Session socket names are under `sessions/`.
- Receipts are private JSON files named by UUID under `.contextpins/` in each tested project. The tool adds a local ignore file containing `*` there. It does not edit your project-level ignore file. Receipts store the named test, watched paths, hashes, thread when available, time and outcome. They omit test output and note text.
- The client requests up to 100 loaded thread IDs on the chosen socket and asks for metadata for the active directory. It intersects the results locally. Codex may return titles and previews. These are never written to the note database. The tool does not read conversation files or request turn item bodies. Codex itself can retain submitted messages as part of normal session history.
- After `forget ID --yes`, a delayed agent command can still write a new project receipt. A damaged or unrecognized file is left for manual inspection. Deleting local state removes duplicate protection.
- To remove all local state, close the sessions and inspect the chosen state directory and each project's `.contextpins/`. Remove only files belonging to this tool, including any leftover receipts and their ignore file. Delete empty directories. For a skill-only install, the two skill files and their empty directories are all that was added. The demo uses its own temporary directory.
