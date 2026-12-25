# What survives a fresh Codex process?

A raw user message sent with `thread/inject_items` survived restart even when the thread was idle. In all 12 injection trials the next explicit request after restart included the message, yet the app server returned no additional `userMessage` in the turn history. A tool that switches to injection when Steer fails could leave a durable instruction the user cannot review in that history.

The two CLI builds produced identical results across 24 trials. Each row combines three runs on [0.178.0](../lab/results/injection-178.json) and three on [0.180.0](../lab/results/injection-180.json). The counts refer to the added message only.

| Method and thread state | Accepted | Same-turn continuation included one copy | One additional user item in events and reopened history | First explicit request after restart included one copy |
| --- | ---: | ---: | ---: | ---: |
| `turn/steer`, active | 6/6 | 6/6 | 6/6 | 6/6 |
| `thread/inject_items`, active | 6/6 | 6/6 | 0/6 | 6/6 |
| `turn/steer`, idle | 0/6 | No continuation | 0/6 | 0/6 |
| `thread/inject_items`, idle | 6/6 | No continuation | 0/6 | 6/6 |

For Steer, the sender specified the original turn and supplied a client message ID. Every active reply confirmed that turn. Each matching user item retained the ID. Every idle attempt targeted the finished turn and returned `-32600`. The raw injection carried only a thread ID and a user-role message. Its success reply was an empty object.

## Method and limits

Each trial used an isolated Codex home, one private Unix socket, a scripted loopback model and a single submission. Two multiline Unicode text fragments surrounded a one-pixel inline PNG. The counter required both fragments, the identical PNG and the original order in one user message. The active trials held a synthetic command open until the reply. All 12 commands finished successfully and the next request contained their result. The seed task remained present.

We counted completed user items and inspected `thread/read` before shutting down the local app server. We started a fresh process, checked `thread/resume`, sent one explicit follow-up, and checked `thread/read` again. The additional item count stayed the same throughout. No extra model requests occurred in the 150 ms observation windows after submission to an idle thread or after resume. A separate new thread in the same folder contained neither the original task nor the added content in 24/24 controls.

One copy means one occurrence **per measured request**. The experiment covers an orderly restart, ordinary root threads and the app server's structured turn history. It does not establish exactly-once delivery under retries, recovery after a crash, behavior across compaction, what every UI renders or whether a model follows an instruction.

From the source checkout, run `python3 -B -m lab.injection --repeat 3` for one build. Use `--codex /path/to/codex` to select another executable. The JSON reports group equal observations and exclude message bodies and identifiers.
