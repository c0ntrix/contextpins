# One archive note during a running Codex test

From the repository root on macOS, use Python 3.9+ and a local Codex CLI.

```sh
python3 -B -m lab.story.bound
python3 -B -m lab.story.bound --codex /path/to/another/codex
```

Each run prints one JSON line. [The recorded runs](bound.jsonl) cover Codex CLI 0.178.0 and 0.180.0.
The harness starts a private Codex app server with a fresh home and a scripted model on
`127.0.0.1`. It needs no account or external service. It installs ContextPins in the temporary
project and registers only this server’s socket for discovery. The project and notes are removed
on exit.

1. The script adds JSON Lines support. A unittest runner pauses `test_jsonl.New.test_rows`
   at test start. In a separate pseudo-terminal the harness runs
   `contextpins note --fixture archive-2019.csv`, checks the displayed thread and turn, then types
   “Keep archive-2019.csv working too. 7,25 should import as 725 cents.”
2. The CLI reports **accepted** and **OPEN** before the test resumes. The next task request
   must contain the full note once. The script constructs a recorder command from the local note
   ID and known files. It never executes text copied from a model request.
3. Codex runs the recorder and repeats the JSON Lines test. The [archive test](archive_story.py)
   reads the pinned UTF-8 file with its byte order mark, `sale;7,25` and CRLF, and asserts
   `[725]`. **PASS** covers this test. Only the input was pinned in advance.
4. After the server stops, deleting BOM handling from `importer.py` makes the receipt **STALE**.
   Separate reruns confirm that the archive test now fails while JSON Lines still passes.
5. The harness types `contextpins recheck ID` with the short ID into a local terminal,
   inspects the preview and confirms. The archive test fails again. The local result appears
   separately and the original project recording stays byte-for-byte identical.

CSV handling was already intact before the note. The scripted response to the note records the check. No CSV repair was needed.

Both runs had one gate start and finish, one completed turn and an empty queue. The counts
`[0, 1, 1]` refer to copies in user content across three task requests. The last request retains
the same note in history. This verifies delivery and local test recording with a scripted response.
It cannot establish how a live model would use the note.
