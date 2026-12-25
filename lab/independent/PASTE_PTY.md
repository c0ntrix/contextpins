# Manual paste into a running terminal task

Prepare the note in a second terminal in the same project. Review it, select the intended active Codex turn and submit the four lines once. Check that the task is still running when you press Enter. In this setup pasting alone left text in the composer.

| Action | Exact copies by model request | Turn containing the addition | Trials |
|---|---|---:|---:|
| Paste and press Enter during the command | 0, 1 | 1 | 6/6 |
| Paste and press Enter twice, repeating the whole action | 0, 2 | 1 | 6/6 |
| Paste during the command, press Enter after completion | 0, 0, 1 | 2 | 6/6 |

Each row combines three runs on [0.178.0](paste-pty-178.jsonl) and three on [0.180.0](paste-pty-180.jsonl). Each trial used one freshly prepared note. Repeating the manual submission created two distinct user messages. ContextPins reported one manual note with no bound thread or turn and no recorded test both before and after submission.

## What was measured

The [probe](paste_pty.py) starts ordinary Codex with the JSON Lines goal and the [loopback fixture](TUI_PROBE.md). Once the gated command starts, a separate process invokes the installed executable with `paste --fixture archive-2019.csv`. It supplies the archive requirement containing `7,25` via standard input. The probe checks the fixture digest, then sends the four output lines after the copy instruction as one bracketed paste, without the final printing newline. It never uses the clipboard or executes the generated command.

The original goal appeared once in all 42 task requests. The gated command completed once with exit code zero in each trial. The late case waits for the recorded first turn completion before pressing Enter. Each trial also made one separate title request without the addition. The fixture measures the contents and timing of requests to a scripted model. Timings include a controlled delay before releasing the command. It cannot establish whether a live model will follow the requirement or whether the user selected the intended thread.

## Reproduce

Use Python 3.9+, POSIX PTYs and your chosen native Codex CLI on PATH. From the project root, point the probe at an installed ContextPins executable.

```sh
python3 -IB lab/independent/paste_pty.py --contextpins "$HOME/.local/bin/contextpins" --repeat 3
```

As with the other probes, use a temporary directory outside a Git checkout. The probe exits nonzero on any mismatch.
