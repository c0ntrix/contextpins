# ContextPins

> “Oh, and the old CSV still has to work.”

**Which test checked that file?** And has the importer changed since?

ContextPins is a free [Codex skill](skills/contextpins/SKILL.md). It asks Codex to check the original task and each late requirement separately. The optional macOS CLI saves local Python `unittest` results and flags changes to the files you picked.

## Already working? Send this in Steer

```text
Finish the current safe step. Keep JSON Lines working and import 7,25 from
archive-2019.csv as 725 cents. After the last edit, test both and name
each test and result, or tell me what's still open.
```

Adapt the example to your task. Name the fixture if it might be ambiguous. This works as a request in the client you already use. Check that the task is still running and choose **Steer**. Sending after it finishes can start another turn.

| Your intent | What to use |
| --- | --- |
| Add one more constraint | Steer, or a ContextPins note for a local test record |
| Change direction | Explicitly say which earlier requirement is replaced |
| Start another job later | Queue in your client. Check the current mode |
| Stop something dangerous | Use the client's Stop control immediately. Check the actual process and side effects separately |

**A note cannot stop a command.** The client may interrupt a model stream while a tool continues.

## Use the skill on the next task

From this checkout, replace the path with an existing project you trust. This copies the [skill files](skills/contextpins) into its `.agents/skills/contextpins/` directory. Python 3.9+ is enough.

```sh
./run install-skill "/path/to/your/project"
```

1. **Start** with `$contextpins Add JSON Lines support to the importer.`
2. **Steer** with `Keep archive-2019.csv working too. 7,25 should import as 725 cents.`
3. **Read the final reply.** If the archive is missing, a useful answer might be

   > JSON Lines passed `test_jsonl_rows`.
   >
   > `archive-2019.csv` is still open. `test_decimal_comma` passed on a sample row. I couldn't find the archive.

The skill adds instructions only. In [48 terminal trials](lab/independent/SKILL_PTY.md), calling the skill for the first time in a mid-task Steer sent its name without automatically loading its instructions.

## Try a real test in under a minute

From the checkout on macOS, with Python 3.9+ and Codex CLI on PATH, run

```sh
./run demo
```

Press Enter to send a predefined note during a running test. Press Enter again to edit the watched file. Try **i** for an ignored note, **l** for a turn that ends too soon or **w** for a test that passes while the old file still fails.

The demo uses a **real local Codex runtime with a scripted model**, an isolated temporary project and a loopback server. No login, external model or account quota is needed. It runs the importer and separate hidden tests, then removes the temporary project. A passing run includes these lines.

```text
PASS   One named test passed.
test_change.Change.test_requirement  (unpinned)
Watched  subject.py  (unpinned)
...
Original goal   PASS    Addition   PASS
STALE   subject.py changed. Rerun the named test.
```

Only the demo knows the hidden tests. In a real project, review the named assertion and check the original task separately. To see why, run `./run demo --auto --mode weak`. The sample passes with Unix line endings. The old CSV fails with Windows line endings.

## Install the optional CLI

```sh
./run install "$HOME/.local/bin"
"$HOME/.local/bin/contextpins" demo --auto
```

This builds one executable offline and refuses to overwrite an existing file. Use its full path if the directory is outside PATH. No shell profile changes are needed. See [versions and limits](docs/compatibility.md).

**New task.** In your project, start `contextpins codex` and give Codex the original task. This opens the normal terminal UI on a dedicated local app server. Live sessions use your usual Codex settings, permissions and account usage.

**During the task.** In a second terminal in the same project directory, run `contextpins note`. Check the thread and turn, then type the addition. For parallel work, give each session a short local label with `contextpins codex --label imports` and select the matching number. The tool rechecks the exact turn before sending. It never falls back to another turn or retries an uncertain send.

If an existing input file matters, pin its contents before sending. You can leave the test choice to the agent.

```sh
contextpins note --fixture archive-2019.csv
```

If the test passes on a sample and Python never reports an attempt to open the pinned file for reading, the note stays **OPEN**. Opening a file alone cannot prove the test used its contents. Check the assertion.

The note and recording command go to your configured model. Only use trusted tests. See [what is stored and sent](docs/usage.md#storage-and-cleanup).

**On return.** Run `contextpins status`. Read delivery and test status separately. Accepted means the server confirmed the selected turn. Open means a test result or evidence for the pinned file is missing. A pass means one named test ran successfully and the listed file contents still match. A watched file can be unrelated to the test. Review both.

Already in an ordinary private CLI or Desktop session? Stay there and use Steer. For an optional local record, `contextpins paste` prints a request you can paste yourself. Manual delivery and the target remain unconfirmed. See [existing sockets, drafts and pinned tests](docs/usage.md).

## Remove it

- Use `contextpins status` in each project and `contextpins forget ID --yes` for each local note you want erased. This also removes its recognized receipt and duplicate protection. It cannot revoke a message already sent.
- For the skill, remove only `.agents/skills/contextpins/SKILL.md` and `.agents/skills/contextpins/agents/openai.yaml` in the project where you installed it. Keep any edits you want. Remove the empty `agents` and `contextpins` directories to allow a clean reinstall.
- Close dedicated sessions. Delete the installed file with `rm "$HOME/.local/bin/contextpins"` if you used the path above. See [storage and cleanup](docs/usage.md#storage-and-cleanup) for leftover directories and custom paths.

## What we measured

In the gated tests, native Steer already delivered the note in time. Asking for a regression test is a strong baseline. The CLI adds a saved, per-note result that can become stale. No improvement in model reasoning or user productivity has been established.

[Reproduce the comparison](docs/experiments.md) · [Test suite](tests) · [Compaction and quota failures](docs/compaction.md) · [Third-party code](vendor/README.md)

[MIT](LICENSE) © 2026 c0ntrix. The vendored WebSocket client retains its [BSD license](vendor/websockets.LICENSE).
