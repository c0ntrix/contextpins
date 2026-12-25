# ContextPins

> “The old import file still has to work.”

You remembered halfway through a refactor. Which test ran against that file? Has the importer changed since?

ContextPins is a small [Codex skill](skills/contextpins/SKILL.md) for reporting late requirements alongside the original goal. The optional macOS command line tool keeps a local record for Python `unittest` projects.

## Already working? Send this in Steer

```text
Keep the old import file working. Finish the current safe step and continue the
original task. Add a regression test for the old file. Check both goals and
name the test and result, or tell me what's still open.
```

Replace the first sentence with your requirement. Name the fixture if it might be ambiguous. This works as a request in the client you already use. Check that the task is still running and choose **Steer**. Sending after it finishes can start another turn.

| Your intent | What to use |
| --- | --- |
| Add one more constraint | Steer, or a ContextPins note for a local test record |
| Change direction | Explicitly say which earlier requirement is replaced |
| Start another job later | Queue in your client. Check the current mode |
| Stop something dangerous | Use the client's Stop control immediately. Check the actual process and side effects separately |

**A note cannot stop a command.** The client may interrupt a model stream while a tool continues.

## Use the skill on the next task

From this checkout, install the two [skill files](skills/contextpins) in a project you trust. This requires Python 3.9 or later. No package install is needed.

```sh
tool="$PWD/run"
cd /path/to/your/project
"$tool" install-skill
```

Start the task with the skill selected, for example `$contextpins Add JSON Lines support to the importer.` Later, send the short note in Steer. The skill asks for a named check per addition in the usual final answer. It has no background process, storage or delivery channel. A skill name typed mid-task did not automatically load its instructions in our [terminal tests](lab/independent/TUI_PROBE.md).

## Try a real test in under a minute

From the checkout on macOS, with Python 3.9+ and Codex CLI on PATH, run

```sh
./run demo
```

Press Enter to send a predefined note during a running test. Press Enter again to edit the watched file. Or try **i** for a model that ignores the note and **l** for a turn that finishes too soon.

The demo uses a **real local Codex runtime with a scripted model**, an isolated temporary project and a loopback server. No login, external model or account quota is needed. It runs the importer and separate hidden tests, then removes the temporary project. A passing run includes these lines.

```text
PASS   One named test passed.
test_change.Change.test_requirement  (agent-selected)
Watched  subject.py  (agent-selected)
...
Original goal   PASS    Addition   PASS
STALE   subject.py changed. Rerun the named test.
```

Only the demo knows the hidden tests. In a real project, review the named assertion and check the original task separately.

## Install the optional CLI

```sh
./run install "$HOME/.local/bin"
"$HOME/.local/bin/contextpins" demo --auto
```

This builds one executable offline and refuses to overwrite an existing file. Use its full path if the directory is outside PATH. No shell profile changes are needed. See [versions and limits](docs/compatibility.md).

**New task.** In your project, start `contextpins codex` and give Codex the original task. This opens the normal terminal UI on a dedicated local app server. Live sessions use your usual Codex settings, permissions and account usage.

**During the task.** In a second terminal in the same project directory, run `contextpins note`. Check the thread and turn, then type the addition. With several tasks, select the matching number. The tool rechecks the exact turn before sending. It never falls back to another turn or retries an uncertain send.

**On return.** Run `contextpins status`. Read delivery and test status separately. Accepted means the server confirmed the selected turn. Open means there is no recorded result. A pass means one named test ran successfully and the listed file contents still match. A watched file can be unrelated to the test. Review both.

Already in an ordinary private CLI or Desktop session? Stay there and use Steer. For an optional local record, `contextpins paste` prints a request you can paste yourself. Manual delivery and the target remain unconfirmed. See [existing sockets, drafts and pinned tests](docs/usage.md).

## Remove it

- Use `contextpins status` in each project and `contextpins forget ID --yes` for each local note you want erased. This also removes its recognized receipt and duplicate protection. It cannot revoke a message already sent.
- For the skill, remove only `.agents/skills/contextpins/SKILL.md` and `.agents/skills/contextpins/agents/openai.yaml` in the project where you installed it. Keep any edits you want.
- Close dedicated sessions. Delete the installed file with `rm "$HOME/.local/bin/contextpins"` if you used the path above. See [storage and cleanup](docs/usage.md#storage-and-cleanup) for leftover directories and custom paths.

## What we measured

In the gated tests, native Steer already delivered the note in time. Asking for a regression test is a strong baseline. The CLI adds a saved, per-note result that can become stale. No improvement in model reasoning or user productivity has been established.

[Reproduce the comparison](docs/experiments.md) · [Test suite](tests) · [Compaction and quota failures](docs/compaction.md) · [Third-party code](vendor/README.md)

[MIT](LICENSE) © 2026 c0ntrix. The vendored WebSocket client retains its [BSD license](vendor/websockets.LICENSE).
