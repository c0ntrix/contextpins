# Which log came first?

The export uses UTC. The backup uses the clock on the wall at the facility. The logs show the same day.

```text
14:02 UTC     Export finished
09:14 local   Backup started
```

Codex has already started reading the logs when you remember that the wall clock is five hours behind UTC.

## Try it on your next test run

If you already know the previous run time, try this in a project you trust.

> Time the usual test suite once. Report failures and elapsed time. If you have a baseline, include the difference.

While it’s running, use `contextpins` in a second terminal in the same folder and add the actual baseline. Include the machine and date if they matter. If Codex finishes while you’re typing, the command refuses the late draft. You can try that part deliberately with a short test.

## Try it in a scratch folder

[Install the plugin and command](../INSTALL.md) and review the hooks. Save this short file as `audit.py` in a new folder. The delay gives you time to enter the note.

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
