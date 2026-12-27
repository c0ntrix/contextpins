# Record and recheck a Python test

Looking for the note window or a waiting note? See [Add a note](../README.md#add-a-note). The instructions below use the **full test recorder** from a [source checkout](requirements.md#try-the-beta). The small command installed with the plugin does not include it.

The skill, manual paste and bound note are independent. Use the smallest one that fits. Without a local helper, use [the Steer text](requirements.md#already-working-steer-without-installing-anything) in the client you already use.

Only run tests from a project you trust. The recorder starts Python code with the caller’s permissions. The message includes the recording command. A model may see your requirement and the supplied paths.

Throughout this guide, use `"$HOME/.local/bin/contextpins"` if you installed to that directory and it is outside PATH. You can also use the absolute path to the checkout’s `run` file from your project directory.

## One project, two terminals

In a project you trust, start `contextpins codex` in the first terminal. Submit a task as usual. While the task runs, open the second terminal at the same path.

```sh
contextpins targets
contextpins note
contextpins status
```

With `note`, Enter at the context prompt submits the generated message immediately. Use `--draft` to hold just the note and its target locally. Use `paste` if you want to review the full generated text before deciding whether to submit it yourself.

For parallel work, `contextpins codex --label invoices` adds a local label to the socket name and the target list. Use a short label without sensitive information. The first line has a separate job field. `Job [—]` means no label was supplied. The label is a visual aid. A target includes the exact folder, private server instance, thread, turn and start time. If the task is unnamed, compare its IDs and start time. Cancel with Ctrl+C if uncertain. No task is selected by recency. If the final check finds a changed or ineligible target, nothing is sent. The server checks the turn ID at submission. Other conditions can still change in between. A rejection or missing reply is possible.

If the command needs to run without a terminal, supply the 16-character target key shown by `targets`. Use the real target from the same directory.

```sh
contextpins targets --json
contextpins note --target "$target" 'Keep archive-2019.csv working.'
```

A typed note is a single line of up to 4096 UTF-8 bytes. Prefer the interactive prompt for sensitive project details. Inline text may enter shell history. Keep secrets out of notes and tests.

## Existing sessions

- `contextpins paste` asks for a note, saves it locally, then prints the entire user message. Copy only the text below the instruction. Use the same project folder for the CLI and the coding task. Confirm that the intended turn is still active before you paste it into Steer. The tool never reads or writes your clipboard.
- Each `paste` command creates a new note, even for the same text. Keep the ID above the message and check `contextpins status ID`. Editing the prose in Codex leaves the locally saved wording unchanged. Reusing the same recording command updates its original ID. Use `contextpins forget ID --yes` to remove an unused copy.
- Check the composer again **before pressing Enter**. If you are unsure whether you sent the note, check the thread before pasting again. [In our terminal trials](../lab/independent/PASTE_PTY.md), submitting the same message twice delivered two copies. Submitting after completion started a new turn.
- If you already own a running, compatible local app-server socket, try `contextpins targets --socket "$socket"` and then `contextpins note --socket "$socket"`. Use an absolute path to the socket, without `unix://`. Only use endpoints you trust.
- `--shared` is an opt-in lookup of the existing control socket under CODEX_HOME, defaulting to `~/.codex`. It does not start a daemon. The [existing-session comparison](existing.md) shows the default private stdio control. Desktop and private in-process CLI sessions may expose no compatible endpoint. Do not open network access or change configuration for this.
- If a dedicated server appears unavailable, inspect the original session. Incomplete automatic discovery requires an explicit `--target`. This prevents a different active job from becoming the implicit selection.

## Drafts and tests

```sh
contextpins note --draft
contextpins status
contextpins withdraw ID
```

Use `contextpins send ID` instead of withdrawal to attempt a draft once. Replace ID with the prefix in status, usually eight characters. A prefix must be unique in the current project. A draft can outlive its original turn. Sending it will never start a replacement task. Creating the same automatic note with the same test and file choices in the same turn returns the stored item while it exists. To send a saved draft, use its ID.

To pin a specific test and implementation before typing a note, use an existing test method and project-relative regular files.

```sh
contextpins note --test test_import.Legacy.test_2019 --watch importer.py
```

If the important detail is an existing example, pin the input itself. This is a useful default for compatibility work.

```sh
contextpins note --fixture archive-2019.csv
```

You can combine these options. Use `--test` for a test method defined in a file that already exists. The CLI checks its definition without loading project code. Use `--fixture` for a file whose contents must stay fixed. Both are hashed before submission. Any later change to a fixed input or test file invalidates the pin, including an unrelated edit in that test module. Review the change. Restore the original if appropriate, or make a fresh note describing the deliberately revised criterion. A rerun with the old fingerprint cannot accept a new fixture.

Use `--watch` for implementation files that should be edited as part of the task. These are hashed when the test runs. Keep the original flags and append `--watch=amounts.py` if the change also depends on a local module such as `amounts.py`. A later edit to that file will make the result **STALE**. Files outside this list and the test file can change without warning. If you omit the test or watches, the generated request asks the agent to choose. Manual `paste` accepts the same options. Keep test, implementation and fixture files distinct.

For `--fixture`, have the test open the actual file in Python and assert what the program does with its contents. A passing test that only uses a sample leaves the item **OPEN** if a pinned input was missed. The isolated test worker looks for a Python [open event](https://docs.python.org/3/library/audit_events.html) in read mode for each pinned path while the single test suite runs, including setup and teardown. It keeps no access log. An import-time read, native library, `os.open`, subprocess or path alias can evade observation. Even an unsuccessful open attempt can emit this event. A test could open the file, discard its contents and pass. Review the actual assertion. The [Python audit hook](https://docs.python.org/3/library/sys.html#sys.addaudithook) lives only inside that disposable worker.

This shortened example shows the command shape only. Keep the entire generated command, including all constraint flags, and replace only its placeholders.

```sh
python3 -I ./bin/contextpins record NOTE_UUID test_import.Legacy.test_2019 --watch=importer.py
```

The actual command includes the full note UUID, the test and file names and a path to your copy. Generated commands carry a project key derived from the canonical folder, its identity and the note UUID. A copied command fails in a different checkout before any test import. A bound send adds an expected thread ID. Each pinned test or input adds its SHA-256 digest. Paths are relative for a tool installed in the project, use "$HOME" for a home installation and may be absolute elsewhere. **Submitted text and commands are ordinary user input.** A [prompt hook can block an accepted note](hooks.md) before the model sees it. Codex may decline or require approval. Its sandbox must be able to read the executable and write to the project. Leave an item open when a command is unsuitable. Never loosen permissions to make a receipt appear.

Only run trusted tests. Python's isolated mode reduces import surprises. Tests still execute arbitrary project code with the caller's permissions and environment. The runner expects one method defined directly on a Python `unittest.TestCase` in an importable module under the project root. It has a 60-second timeout. There is no dependency installation or automatic test discovery.

The worker matches the loaded method to the file, name and definition line. It rejects duplicate definitions, ambiguous aliases and custom wrappers that can replace the selected test. Standard `unittest.mock.patch` decorators are supported. These checks cannot establish that an assertion ran. Reported unawaited coroutines, uncaught Python thread failures and unhandled errors on the default isolated async test loop are checked. Custom handlers and subprocesses can hide failures. Skips, expected failures, zero tests and invalid identities cannot give a current pass. A timeout does not ensure every descendant process stopped.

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
| STALE | A tracked file changed or is unavailable, the test started too early, or a newer task recording superseded the local result. Check the reason before rerunning. |
| FAIL | The test failed. |
| SKIPPED | The check was skipped or marked as an expected failure. |
| ERROR / INVALID | The run failed to complete reliably or the record cannot be accepted. Review the detail. |

### A fresh check after you return

If only implementation files changed, use the short ID from `status` in the same project and local home.

```sh
contextpins status
contextpins recheck ID
contextpins status ID
```

Check the directory, test method and file list. Type `v` and Enter to view up to 32 lines of the method before deciding. Inspect the file at the displayed line for more detail. Imports, setup and other project code can also run. Answer `y` only if you trust that code. Enter alone cancels. Input and output must both be terminals. A recheck runs the same test locally with your permissions, even if the original task has ended. The helper sends no message and makes no connection to Codex. Project code can have its own side effects.

The original recording and delivery are preserved. The most recent local recheck appears separately. It is tied to the exact recording by a digest. A newer recording makes that local result **STALE** even if no files changed. The detail preserves the previous result. A new local recheck replaces the old local result. For example, a **STALE** recording and a local **FAIL** mean that the listed files changed and the test then failed locally. A local **PASS** does not establish that the agent received or acted on a note. Review the assertion and the scope of each run.

The prior test method must be available. The test module and any fixed input must still match. A note that never got a named check has nothing to rerun. Missing or unreadable files, damaged records and a mismatched project or thread can prevent a recheck. An interrupted recording needs a fresh result in the original workflow. If you changed the acceptance criteria deliberately, review them and create a fresh note when appropriate.

A comma inside a file name is quoted. Non-ASCII test IDs and paths show a second, escaped spelling in brackets so invisible characters are visible. The actual command and structured JSON fields retain the original names.

A preview is not a sandbox. The helper compares file contents again after confirmation and checks for drift around the test. It cannot provide an atomic snapshot of a working tree or stop concurrent edits. Avoid running it during writes. Two simultaneous local rechecks of the same recording cannot run together. An interrupted local recheck can be explicitly repeated.

When more than one note exists, a compact table groups each note ID with its job, delivery, recorded test and latest local recheck. A dash means no applicable entry in that column. The job column uses a session label or thread suffix. A manual note has no bound job. Look up one note using `status ID`. The JSON fields `check` and `local_check` contain the two observations, with `null` for an absent recheck.

Reuse the full generated `record` command with its original flags for a new task-side recording. The worker can report a passing test in isolation even if a flag was omitted. Check `status ID` to see which result applies to the note. It requires the full note UUID and any original project, test, thread and input constraints. A bound recording requires the selected thread. The short ID is intended for local commands like `status` and `recheck`. A regular `unittest` run alone cannot update either record.

**Different homes.** Check status from the same local environment where you created the note. A worker may be able to write a project receipt without seeing your local notes database.

A record links a note UUID and, for bound sends, a thread. The shell environment lacks a verified turn ID. A later run in the same thread can record a new result. A manual receipt does not verify its thread. Local receipts are editable by processes with the same user permissions. A weak assertion can pass. Dependency changes, environment changes and edits to files outside the watch list are invisible. Reverting a file to its exact recorded bytes restores the hash match.

## Storage and cleanup

- Notes, pins, timestamps, absolute project paths and, for bound messages, the socket path (including any label) and target IDs are stored locally in `~/.local/state/contextpins/notes.sqlite3`. Override the private directory with `CONTEXTPINS_HOME` in both terminals. Use a location outside the project and other Git checkouts, mode 700. Remove notes before moving the project. The default path is checked against the current directory and Git checkouts too. The database is mode 600 and unencrypted. Session socket names are under `sessions/`.
- Receipts are private JSON files named by UUID under `.contextpins/` in each tested project. The tool adds a local ignore file containing `*` there. It does not edit your project-level ignore file. Receipts store the named test, watched paths, hashes, thread when available, time and outcome. They omit test output and note text.
- The client requests up to 100 loaded thread IDs on the chosen socket and asks for metadata for the active directory. It intersects the results locally. Codex may return titles and previews. These are never written to the note database. The tool does not read conversation files or request turn item bodies. Codex itself can retain submitted messages as part of normal session history.
- The latest independent recheck lives under `rechecks/` in the private state directory. It has a separate local marker, a SHA-256 digest of the original receipt and no thread ID. A local result cannot stand in for the project recording.
- `forget ID --yes` removes the note and recognized records in both locations. After removal, a delayed agent command can still write a new project receipt. A damaged or unrecognized file is left for manual inspection. For an invalid JSON file, `recheck` gives the name and distinguishes project records from private rechecks. Preserve the file until you have checked which record was affected. Deleting a bound note removes its duplicate protection. Manual paste has none.
- To remove all local state, close the sessions and inspect the chosen state directory and each project's `.contextpins/`. Remove only files belonging to this tool, including any leftover receipts and their ignore file. Delete empty directories. For a skill-only install, the two skill files and their empty directories are all that was added. The demo uses its own temporary directory.
