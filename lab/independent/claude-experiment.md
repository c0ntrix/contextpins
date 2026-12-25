# Independent Claude Code transport check

This optional experiment uses a real Claude Code process with scripted responses. It measures the headless CLI, not a Desktop or terminal UI. No model or account is involved.

## Run locally

Use macOS, Python 3.9 or newer, `/usr/bin/sandbox-exec` and an existing trusted native Claude Code executable. Run from this directory. The supplied results were recorded on 2026-12-25 with Claude Code 2.1.358 on macOS 27.3 arm64.

```sh
python3 claude_probe.py --claude /absolute/path/to/claude --runs 5 --out new-results.json
```

The probe refuses to run without the OS sandbox. It creates a new temporary home and CLI process for each case. Each CLI has a fresh synthetic token, a single allowed loopback port and permission for the fixed fixture scripts. It receives no inherited account variables. Telemetry, updates and session persistence are disabled. The fixture records counts and timings only. Remove the output JSON to discard your run. The binary and third-party package are not bundled.

## What was measured

The first scripted response starts a Bash command that writes a start marker, waits for a release file and writes an end marker. The probe submits a note after seeing the start, typically at 30 ms or 240 ms, and releases the gate at about 320 ms. The second scripted response selects a fixed patch based on the actual user text received by the loopback server. A third response says it is done. A separate local check reads the resulting route table for both the original GET/POST mapping and a legacy GET alias. No application server or real model runs here.

The first user message asks for two current routes. The late note adds `GET /legacy-v1/orders.json`. The framed condition prepends the German context-only sentence from the brief. The notes are supplied as plain user input over [stream-json](https://code.claude.com/docs/en/cli-reference). [Interactive queue behavior](https://code.claude.com/docs/en/interactive-mode#queue-messages-while-claude-works) is documented separately.

In [45 fresh runs](claude_results.json), the synchronized Bash step and the patch each completed exactly once in 45/45. All yielded three Messages requests and one successful CLI result. The original task remained in every request. In all 20 ordinary note trials the CLI supplied its own instruction to address the new message while continuing the turn. The same note appearing in the subsequent request's conversation history is expected.

| Case | Runs | Note counts by request | Original passes | Alias passes | Median ms to first request with note |
|---|---:|---|---:|---:|---:|
| No message | 5 | 0, 0, 0 | 5 | 0 | — |
| Short, early | 5 | 0, 1, 1 | 5 | 5 | 332.9 |
| Short, late | 5 | 0, 1, 1 | 5 | 5 | 110.7 |
| Framed, early | 5 | 0, 1, 1 | 5 | 5 | 331.8 |
| Framed, late | 5 | 0, 1, 1 | 5 | 5 | 113.4 |
| Two deliberate submissions | 5 | 0, 2, 2 | 5 | 5 | 329.8 |
| Withheld until request 2 | 5 | 0, 0, 1 | 5 | 0 | 121.5 |
| Fixture ignores note | 5 | 0, 1, 1 | 5 | 0 | 331.2 |
| Fixture abandons original goal | 5 | 0, 1, 1 | 0 | 5 | 331.8 |

The timing starts at the input write and includes the remaining gate delay. Withholding means the harness deliberately sends after the second request has reached the server. It is a detector check, not a claim that the CLI delayed the message. An echoed input alone does not demonstrate model understanding. The two failure cases return successful CLI results even though one independent check fails. The fixture demonstrates why the two outcomes must be checked separately. It cannot establish that the longer prompt improves real work.

The process exits with status 1 for an unexpected result and preserves the row data in a new output file. A missing executable, inability to synchronize or startup failure is an environment error. There is no fallback to a live provider.
