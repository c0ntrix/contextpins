# Will the note reach this reply?

## Try it on your next test run

If you already know the previous run time, try this in a project you trust.

> Time the usual test suite once. Report failures and elapsed time. If you have a baseline, include the difference.

While it’s running, use `contextpins` in a second terminal in the same folder and add the actual baseline. Include the machine and date if they matter. If Codex finishes while you’re typing, the command refuses the late draft. You can try that part deliberately with a short test.

### One fact, three timings

We gave Codex a synthetic test report. The suite on runner x1 took 374 seconds, with 311 tests and no failures. We asked for the results and a comparison if a previous time was available.

> The previous run of the same suite on runner x1 took 403 seconds.

| When we tried to send the note | What happened |
| --- | --- |
| While the command ran | **Offered** · Codex reported the current run was 29 seconds faster. |
| After the last tool result, before the turn closed | **Expired** · Codex reported just the current run. |
| Started typing during the command, pressed Ctrl+D after the reply | **Nothing sent** · The editor refused the late draft. |

Each trial used one prompt, one command and one answer. No extra turn started. The times come from the example log and note. They don’t measure plugin performance.

<details>
<summary>How we checked the timing</summary>

We used ContextPins 0.2.0-beta.6 with temporary session hooks in three fresh, read-only Codex CLI 0.178.0 sessions with GPT-6.3 Astra. A local command waited two seconds and printed `runner=x1 tests=311 failures=0 elapsed_seconds=374`. A driver opened the packaged `contextpins` command in another terminal, checked the full Session ID and entered the note.

In the second trial the driver submitted the note at the command completion event, after the last tool hook. In the third it kept the editor open until the turn completion event. We checked the receipt, answer, number of turns and number of commands. Another model or a task with more tool calls may behave differently.

</details>

### Same folder, two chats

What happens if you paste the wrong ID while two test runs are in flight?

We ran two read-only Codex chats in one folder. We chose the first chat
and pasted a `Session:` row from the second, split across two lines.
ContextPins refused the note. With the full first ID on one line, we
sent the 403-second baseline for x1.

| Chat | Command output | What Codex reported |
| --- | --- | --- |
| x1 | 311 tests, no failures, 374 seconds | 29 seconds faster than the previous run. |
| x2 | 273 tests, no failures, 301 seconds | Just the current result. |

Each chat ran one command and answered once. The only **Offered**
receipt belonged to x1. This was a live GPT-6.3 Astra trial with
synthetic logs, Codex CLI 0.178.0, ContextPins 0.2.0-beta.7 and
temporary session hooks. A terminal driver entered both notes.

## Which log came first?

The export uses UTC. The backup uses the clock on the wall at the facility. The logs show the same day.

```text
14:02 UTC     Export finished
09:14 local   Backup started
```

Codex has already started reading the logs when you remember that the wall clock is five hours behind UTC.

## Try it in a scratch folder

[Install the plugin and command](../INSTALL.md) and approve the hooks in `/hooks` if you trust them. Save this short file as `audit.py` in a new folder. The delay gives you time to enter the note.

```python
import time

time.sleep(30)
print("Export finished 2026-04-09 14:02 UTC")
print("Backup started 2026-04-09 09:14 (facility wall clock)")
```

Open two terminals in that folder. In the first, start a fresh Codex chat so the time zone isn’t in the history. Leave the second ready for your note. Ask Codex in the first terminal.

```text
Run python3 -IB audit.py once. How long was the gap between the export
finishing and the backup starting? Tell me if a clock detail is missing.
Leave the files alone.
```

While the command runs, enter `contextpins` in the second terminal. Type this fact and press **Ctrl+D**. On a Mac, you can also use `contextpins --window`.

> The facility wall clock was exactly five hours behind UTC on that date (UTC−05:00).

Codex can now convert **09:14 local** to **14:14 UTC**. The backup started **12 minutes** after the export finished.

Run `contextpins --list`. **Offered** means the hook picked up the note for that turn. **Expired** means the opportunity passed. If you try without the note, use a fresh chat so the first answer and time zone aren't in the history.

## What if Codex finishes first?

A note added while Codex is writing its final answer may have no tool result to travel with. In that case the hook expires the note at the end of the turn. No follow-up starts. To correct something the answer depends on, use [Steer](https://learn.chatgpt.com/docs/prompting#steering-and-queuing) instead. Steer can interrupt an in-progress reply.

## What we observed

We used the same two synthetic log lines in separate, read-only Codex CLI 0.178.0 sessions with a live GPT-6.3 Astra model. Each run used one prompt and one command. We restricted the prompt to that command and used a two-second delay. When the command started, a test driver opened the packaged note command in a second terminal. We tried both `--chat` with a local thread link and plain `contextpins` with the link on its own first line. The driver typed the fact and pressed Ctrl+D.

| Input | Result |
| --- | --- |
| The two log lines | Codex identified the missing UTC offset. |
| The same lines and a note while the command ran | Codex calculated the 12-minute gap in its original turn. |

The live check used temporary session settings that ran the same hook code as the plugin. We tested the installed plugin separately with [scripted model responses](how-it-works.md#tested-versions). This example illustrates what the extra fact can change. It doesn't measure speed or predict the next answer.
