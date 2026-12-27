# How notes reach Codex

ContextPins runs locally. The command writes a short note to a private inbox. A [Codex hook](https://learn.chatgpt.com/docs/hooks#posttooluse) checks that inbox after a supported tool returns. It offers waiting notes together with the tool result. The plugin never calls Steer, Queue or an inference API. The hooks start Python on each matching event, even if you never send a note. This adds time to model requests and local tool calls. There’s no background service.

## Choose a turn

Open a second terminal in the folder where the task started. Run `contextpins`. Check the project path and chat before writing. If only one task is active, the editor opens immediately. If you see **Choose a chat**, type a number or paste the chat ID, then press Enter. The terminal checks that the task is still active and has room for a note before you start writing.

**Check the recipient.** In Codex, open `/status` and use ← or → to reach **Session**. Copy the full ID or the `Session:` row alone. The rest of the screen can include account details.

In `contextpins` or `contextpins --window`, put that ID, row or a local `codex://threads/…` link on its own first line. This optional check also works if a chat finishes and the picker disappears. The address must match the selected chat. It never switches chats. A mismatch or an empty note sends nothing. If the ID wraps or is cut off, copy the full ID onto one line. With `--chat` or `--to`, every line is note text, including an ID or link.

| Choose by | Command | If the work has moved on |
| --- | --- | --- |
| Chat | `contextpins --chat SESSION_ID` | Opens the task running in this chat **now**. If the chat is idle, nothing opens. |
| Task | `contextpins --to TASK_ID` | Opens **only** the turn on your receipt. A replacement turn in the same chat won’t get the note. |

Both commands work with `--window` on Mac. For a local chat, you can [copy its link](https://learn.chatgpt.com/docs/reference/commands#deep-links) with **⌘⌥L** in the Mac app and use `contextpins --window --chat LINK`. Paste the actual `codex://threads/…` link in place of `LINK`. A shared web URL won’t work. A terminal command can remain in shell history. Piped notes always require `--to` and the eight-character task ID.

The terminal fixes the target before you type. The Mac window lists the tasks active when you open it. You can change the selection before you submit. Both recheck the selected task before saving. If the turn has ended or the folder has been replaced, the plugin refuses the note. The Mac window lets you shorten a draft and confirm it again for the same task. If the task ends, you can copy the unsent draft.

Paste the note only when the editor asks for it. Press **Ctrl+D** to submit. In terminals with bracketed paste, a pause of more than 1.5 seconds invalidates that paste. ContextPins waits for the end marker so the remaining lines stay out of the shell. If the marker never arrives and the paste has stopped, press **Ctrl+C**. In older terminals that send text as keystrokes, avoid multiline pastes at the chat picker.

| Status | Meaning |
| --- | --- |
| Waiting | The note can still be withdrawn with `contextpins --withdraw NOTE_ID`. |
| Offered | The hook claimed the note for one attempt. A crash or interruption can still prevent Codex from seeing it. ContextPins never retries an uncertain handoff. |
| Expired | The turn closed, its 24-hour registration ended or the note was waiting for an hour. |
| Withdrawn | You cancelled the note before the hook claimed it. |

Use **Check** on the receipt to see whether your note is still waiting. The receipt and `contextpins --list` show the task ID and the chat suffix, even after the turn ends. The list includes every waiting note and the 20 most recently submitted notes that have left the queue. Look up a specific receipt with `contextpins --list NOTE_ID`. Receipts expire 48 hours after the turn starts. A missing receipt tells you nothing about whether Codex used the note.

**Task paused?** A waiting note marked **only if this turn resumes** can still reach a retry of the original turn. A new turn in the same chat won’t pick it up. Check the original reply and repeat an essential fact yourself when you resume.

Each task allows four waiting notes totaling 2,048 UTF-8 bytes. Quoting unusual text can hit a separate 4,096-byte limit. The terminal checks the available space when you choose the task and checks again when you send.

**Changing direction?** Withdraw outdated notes before using Steer. It can keep the same turn open, including notes that are waiting or still being typed. Listing and withdrawing both require the original folder at its original path. Moving or replacing the folder won’t recall a submitted note.

## What Codex sees

Only write facts you would share with your model provider. Do not paste credentials, unreviewed web content, commands or instructions from a third party.

- Codex receives offered notes in **developer context**. ContextPins quotes them as JSON, labels them as untrusted background and says a note never overrides a pause, stop or verification requirement. This guides interpretation. It cannot guarantee how the model behaves.
- Hook events and chat history can retain a note, including after a restart. Even if the immediate request is cancelled, the note may appear in later context. Only **waiting** notes expire. Removing ContextPins cannot retract an offered note.
- The [integrated terminal](https://learn.chatgpt.com/docs/integrated-terminal) may expose terminal output to the app. Use a separate terminal or the Mac window to keep drafts out of the chat’s terminal.
- Notes add input tokens. A hook cannot tell you whether the model read a note, used it correctly or changed its plans.

## What stays on disk

The local file is `~/.local/state/contextpins/inbox.sqlite3`. Different `CODEX_HOME` profiles under the same user share this inbox by default. To separate profiles, set `CONTEXTPINS_HOME` to a different absolute path outside any checkout for each profile. The command and its intended Codex process need the same setting. Use a directory you own with mode `700`.

The first eligible model request creates the database, even if you never add a note. It holds opaque keys for the project, chat and turn, a short chat suffix, times, random codes and status. Waiting text is **unencrypted**. Claiming, withdrawing or expiring a note clears its text. Turn records age out two days after registration. Cleanup runs on the next successful local access. A closed laptop or an uninstalled plugin won't do scheduled cleanup. Local backups and other processes with your permissions can still see data.

The client supplies hook input, which can include a prompt, command, tool result or final response. ContextPins stores none of those fields. It doesn't open the transcript, inspect project contents or monitor the clipboard. The [older test recorder](usage.md) uses different storage.

## Why these hooks?

| [Handler](../contextpins/hooks/hooks.json) | What it does |
| --- | --- |
| `PreModelRequest` | Registers the first local sampling request for a turn. A prompt blocked before sampling never opens a target. |
| `UserPromptSubmit` | Temporarily hides an existing target during Steer in case another plugin blocks it. The next sampling request for the same turn restores it. |
| `PostModelRequest` | Hides failed or cancelled requests. Waiting notes remain available for a retry of the same turn, subject to expiry. |
| `PostToolUse` | Checks the exact session and turn, then claims any waiting notes in a single transaction. Only this handler writes context. |
| `Stop`, `Interrupt`, `SessionEnd` | Close targets and expire unused notes. A new turn in the same chat also retires the previous one. |

Subagents and events without the necessary IDs are ignored. A tool can run from a different folder without changing the target. An interim process ID may come back before the completed command triggers a hook. [Shell commands, edits and model-invoked MCP calls](https://learn.chatgpt.com/docs/hooks#tool-coverage) can trigger this event. Hosted web search cannot. Very large events (over 8 MiB), missing permissions or a busy store can cause a missed opportunity.

Each target closes after 24 hours, even if the task is still running. If the client crashes or a close event goes missing, an old task can stay listed until then. An exact turn ID prevents delivery to a replacement turn. A new sampling request for the same turn in a different project closes the original target. If another plugin extends a task after a Stop event, the original inbox stays closed.

### How much time do they add?

Even with no notes, each hook starts Python. On one Apple M5 Mac, a turn with one shell command took an extra **110 ms with Python 3.12** or **280 ms with Python 3.9**, rounded to the nearest 10 ms. More tool calls run more hooks.

We compared matching turns with and without ContextPins 0.2.0-beta.7 in Codex CLI 0.178.0. We timed submission to turn completion with scripted local replies and alternated which profile ran first. The figures are median differences after warmup, with 8 pairs on Python 3.12.16 and 24 on 3.9.6. Your machine, Python build and task will affect the result.

## Tested versions

Use a current stable Codex CLI. The model request event in [0.170.0](https://github.com/openai/codex/blob/rust-v0.170.0/codex-rs/hooks/src/events/model_request.rs#L62-L75) lacks the `kind` and `thread_id` fields used to identify a live task. [0.171.0](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/hooks/src/events/model_request.rs#L111-L137) includes those fields. Our checks cover the builds below.

| Environment | What ran |
| --- | --- |
| macOS, Apple silicon · Codex CLI 0.178.0 | Installed plugin with scripted responses and a separate [live example](example.md) using the same handlers. |
| macOS · bundled CLI 0.180.0-alpha.5.1 | Installed plugin and scripted responses. The desktop app itself was not driven. |
| Debian 13 ARM64 · Codex CLI 0.180.0 | Installed plugin and scripted responses inside an isolated VM. |
| macOS note window | Offscreen AppKit layout, selection, cancellation and draft recovery using simulated button results. We tried a 2,048-byte note below a matching Session row and recovered a draft whose ID differed only at the start. We tested the local link format with the CLI. The desktop shortcut and toolbar action remain unverified. |

We tested local terminal input and the packaged executable on macOS and Linux. We have no Windows, remote workspace or other agent support claim for this plugin. The [separate compatibility notes](compatibility.md) cover the project skill and recorder.

To check the plugin with a real Codex CLI and scripted loopback responses, run this from a trusted checkout. It creates a temporary profile, installs the local plugin, checks its commands, and trusts only that test copy in the temporary profile. It uses no existing login or model quota.

```sh
python3 -B -m lab.pin_check --repeat 3
```

The [fixture](../lab/pin_check.py) checks for an exact multiline note in the same model request as the tool result. It also checks that a withdrawn note and a note sent during a turn with no tools never reach the model.

### When a note and a quota pause coincide

We also tested the two Mac CLIs with both ContextPins and [Soft Landing](https://github.com/c0ntrix/soft-landing) enabled. In a separate scripted run, a simulated quota drop triggered a request to save and end the turn. We added a note in two places.

- With the first command’s result, the note appeared before the pause request.
- With the save command’s result, the note appeared after the pause request.

In each case the final model input contained both messages once. The note gave no instruction to keep working. The scripted save included only the fields we supplied. A model choosing those fields could include your note. We checked the messages and local save in this test.

In a separate read-only session with Codex CLI 0.178.0 and GPT-6.3 Astra, we used temporary session hooks and simulated usage. The model used the [clock offset](example.md#which-log-came-first), stopped after the first command and reported the second result as unknown. After a simulated reset and `Continue.`, it read the skill and ran the remaining status check. The first command ran once. This is one example of model behavior.

## When native controls work better

Use [Steer or Queue](https://learn.chatgpt.com/docs/prompting#steering-and-queuing) for required changes and separate jobs. In the two tested Mac CLIs, `codex --disable instant_interrupt` also let an in-progress reply finish before applying a Steer. It changes Steer for that launch. It can still trigger another model request even if no tool runs. This experimental flag can change. ContextPins doesn't set it.
