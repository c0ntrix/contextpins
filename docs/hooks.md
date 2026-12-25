# Can an accepted note still be blocked?

**Yes.** In all 12 blocking trials, Codex acknowledged the active turn before a trusted `UserPromptSubmit` hook blocked the late message. The running command finished with exit code 0. The owner received `hook/completed` with status `blocked`, then `turn/completed` with status `completed`. There was no next model request or final answer. The source stayed byte-for-byte unchanged and the original task failed its independent check.

The [recorded results](../lab/results/hooks.jsonl) cover Codex CLI 0.178.0 and 0.180.0 on macOS, two synthetic tasks and three trials per combination. Each row below summarizes 12 trials. The counts show how many times the late text occurred in user messages in each successive task request.

| Hook and input | Steer acknowledged | Copies per request | Original goal passed | Addition passed |
| --- | --- | --- | --- | --- |
| Block the exact late message | 12/12 | 0 | 0/12 | 0/12 |
| Allow both messages | 12/12 | 0, 1, 1 | 12/12 | 12/12 |
| Disable the same blocker | 12/12 | 0, 1, 1 | 12/12 | 12/12 |
| Enable the blocker, send no late message | No send | 0, 0, 0 | 12/12 | 0/12, unrequested |
| Separate fixed `PostToolUse` marker | 12/12 | 0, 1, 1 | 12/12 | 12/12 |

In the last row, the hook returned a fixed `additionalContext` marker after each command. The requests contained 0, 1 and 2 copies in developer messages. The late note stayed in the user role. No hook copied input into its response.

## Reproduce

Run `python3 -B -m lab.hooks` from the checkout to test the Codex executable on `PATH` once per task and mode. Use `--codex` to select one local executable. To reproduce the recorded trial count for a build, run the following command with its executable path in `CODEX_BIN`.

```sh
python3 -B -m lab.hooks --codex "$CODEX_BIN" --repeat 3
```

The [probe](../lab/hooks.py) writes one JSON line per task and mode. It checks that repeated measurements agree and exits nonzero if behavior differs from the table. Each trial creates a temporary home, Codex home, workspace and Unix socket. It verifies the generated command through `hooks/list` and trusts only that hook in the temporary configuration. The blocking hook returns `{"decision":"block","reason":"FIXED_HOOK_DENIAL"}` only for an exact match to the late synthetic message. See [Codex hooks](https://developers.openai.com/codex/hooks/) for the hook format.

The app server and commands are real. A second client sends `turn/steer` while the first command waits. A scripted loopback service chooses edits from the request contents. This measures transport and task outcomes under that timing. It uses no account or live model and tests no Desktop session. An acknowledgment alone cannot establish that the model received, understood or acted on a note.
