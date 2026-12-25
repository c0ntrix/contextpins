# Installed CLI in two terminals

From the repository root, run the following with Python 3.9+, Codex CLI 0.178.0 or 0.180.0, `pgrep` and `ps`. The probe exits nonzero on any failed check.

```sh
python3 -IB lab/independent/product_pty.py --repeat 3 > product-pty-results.jsonl
```

Each trial builds the executable with `run install`. The probe starts `contextpins codex` without a prompt, types a task into the real TUI and waits for a shell command to write its start marker. A second PTY runs an interactive shell in that directory. It types `contextpins note`, checks the displayed thread and turn, then types the addition. A private loopback Responses fixture records which requests contain the marker. Only temporary synthetic sessions are inspected. The probe checks delivery status via `contextpins status --json`.

On macOS 27.3 with Python 3.9.6, all 18 trials per build passed across three timing profiles. Every job, including the three unselected jobs, completed its command once with exit code 0 in a single turn. There were no aborts. All 12 accepted notes appeared exactly once in the next task request. No closed note reached the fixture. The [JSONL results](product-pty-results.jsonl) contain counts and relative timings for 0.178.0. A separate [0.180.0 run](product-pty-180.jsonl) used the same six cases.

| Scenario | Delivery status | Copies in first and next task requests |
|---|---|---|
| Send while running | accepted | 0, 1 |
| Save draft, then send | accepted | 0, 1 |
| Submit identical text twice | accepted | 0, 1 |
| Choose one of two active jobs in the directory | accepted | 0, 1 selected · 0, 0 other |
| Finish after typing and before pressing Enter | closed | 0, 0 |
| Finish after saving a draft and before sending | closed | 0, 0 |

In the two-job case, both commands write to the same gate file. Each has a separate local server, Codex home, rollout and response stream. The probe enters the number matching the intended thread and turn, which can vary with list order.

The scripted model does no implementation or verification. Evidence stays open. The probe observes for one second after completion. These measurements cover immediate delivery with this CLI build.
