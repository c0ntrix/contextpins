# Codex TUI transport probe

A real terminal, a real shell command and a scripted model. This measures delivery and interruption. The model always returns canned text. It cannot tell us whether a real model would understand a note or complete a task.

## Run locally

Requires a POSIX terminal environment, Python 3.9+ and an installed Codex CLI. Run from this directory. The checked baseline is macOS 27.3 arm64, Codex CLI 0.178.0, Python 3.9.6 on 2026-12-25.

```sh
python3 tui_probe.py --check --cases enter tab escape
python3 tui_probe.py --check --repeat 3 > direct.jsonl
python3 tui_probe.py --check --unix --repeat 3 --cases enter tab queue typed-before-finish skill-enter skill-picker skill-mid-tab > unix.jsonl
```

The two full commands reproduce the direct and Unix subsets of `tui-results.jsonl`. Ordering and elapsed times vary. Each line is a separate trial. With `--check`, a divergence from the measured baseline or a harness error produces a nonzero exit. Omit that flag for exploration on another version.

Each run starts a private Codex home, working directory, HOME and temp directory. The fixture uses workspace-write, a random loopback Responses endpoint and no credentials. Updates, telemetry, plugins, hooks, search, the shared daemon and inherited API keys are disabled or omitted. The harness inspects only its own synthetic temporary rollout and the request bodies addressed to the local peer. It retains counts and relative timings. No private rollout, transcript or credentials are required. The optional Unix variant starts its own app server and uses its own socket. It never accepts a path to another session.

## What the counters mean

* A real `exec_command` appends `start`, waits for a release file, then appends `end`. The harness waits for the file before typing. `tool_codes` comes from the matching command completion in this trial's rollout. Missing `end` and an aborted turn in this fixture do not imply that interrupting a real command would undo its side effects.
* `request_ms` lists the arrival time of each task request at the peer. `title_calls` counts extra automatic title requests separately. The fake model identifier is only a configuration string. `title_note_hits` and `title_body_hits` check those auxiliary inputs.
* `user_hits` is the number of literal note markers in user content per task request. `other_hits` checks other message roles. `user_ids` counts distinct matching user item IDs across the history. `note_turns` independently identifies the ordinal task of each matching completed user item. `starts`, `complete` and `aborted` count rollout events.
* All times are monotonic milliseconds relative to the trial. `key_ms` marks submission, or the start of the external queue command. `delay_ms` runs from the first submission to the first matching request. It includes a deliberately imposed wait. For normal tool cases, subtract `release_ms` from the arrival timestamp of that request to isolate delay after release. The three repetitions deliberately vary submission and remaining hold times. `labels` records terminal cues opportunistically and may miss split escape sequences.
* `stream` holds an assistant text delta after the command already ended. `tool-stream` holds the stream after a function item is complete but before response completion, while the tool runs. `peer_closed_early` is detected by socket EOF or reset before the script releases the stream. `*-none` and `*-tab` provide controls.
* `skill-*` uses a local project fixture under `.agents/skills/context-probe`. `catalog` counts its developer catalog path. `mentions` counts the literal dollar-name. `body` and `body_any` count an independent marker present only in SKILL.md, in user and all message roles respectively. `picked` checks the temporary TUI's own selected-skill usage record. `mid` installs the fixture while the command is running.
* `history` forces an additional model step after Enter. `duplicate` submits identical text twice. `double-enter` submits a second empty Enter. `two-notes` uses distinct strings. `typed-before-finish` pastes while the tool runs and presses Enter only after a recorded completion. `late` starts even the paste after completion.
* After releasing the command and any held stream, the probe observes for about 940 ms before inspecting results and closing its own CLI. A missing immediate request says nothing about a later resume. These checks cover one CLI build, HTTP/SSE and synthetic threads only. They do not measure Desktop, model cognition, long-term queue storage, or unattended production safety.

## Results in the bundled records

The initial batch has 84 direct trials (28 cases, three timing profiles), plus 21 over a dedicated Unix server (seven cases, three timing profiles). It generated 243 task requests and 105 automatic title requests to the scripted local endpoint. The original task here is only a gated shell probe. These are transport results.

| Direct TUI, three trials each | Command ended once | Note in next task request | Turn containing the note | Task calls per trial |
| --- | ---: | ---: | --- | ---: |
| No input | 3/3 | 0/3 | none | 2 |
| Enter | 3/3 | 3/3 | 1 | 2 |
| Enter with context prefix | 3/3 | 3/3 | 1 | 2 |
| Tab | 3/3 | 0/3 | 2 | 3 |
| External codex queue | 3/3 | 0/3 | 2 | 3 |

* Enter delays for the three timing profiles were 808, 435 and 148 ms after submission, including the deliberate gate. From gate release they were 26, 22 and 21 ms. These tiny samples measure this machine and local peer.
* A message composed before completion and submitted after completion started a new turn in all six direct and Unix trials of that race. A current draft confers no target binding.
* Enter closed both kinds of held stream early in all six direct trials. Neither no input nor Tab closed either stream early in 12 matched controls. In all three overlaps with an executing shell, the command still finished once. None of the six early stream closures aborted a turn.
* In the history case, the note was present in two consecutive requests with one user item ID. Deliberate duplicate submission created two user item IDs in the next request. Hitting Enter a second time on an empty field created only one.
* Preinstalled skill, typed or selected via the actual picker, gave zero automatic body expansions during steer in all 12 direct and Unix trials. The user message did include the dollar-name. The body appeared at initial invocation (3/3 direct) and on a queued follow-up (3/3 direct), also when installed during a running command and then queued (6/6 direct and Unix). A real model could still choose to open the listed file. No such decision was simulated here.
* An Enter steer followed by Esc aborted the original turn and started a new one with the pending note in all three initial trials. Tab followed by Esc and Enter followed by Ctrl+C had no immediate new request in this observation window.

### Why stop is a separate control

The initial assertion assumed a turn abort would always prevent the gated command from finishing. The raw `errors` field preserves the 11 trials with failed checks among 12 interruption trials. The shell wrote its final marker and returned exit code 0 in those 11. No other baseline expectations failed. This led to a new prospective check for the abort event **before** the release file exists. The current `--check` requires this ordering and records either observed command outcome separately. It does not interpret turn abort as confirmation that a shell process has stopped.

```sh
python3 tui_probe.py --check --repeat 6 --cases escape enter-esc tab-esc enter-ctrlc > stop-recheck.jsonl
```

In the bundled `stop-recheck.jsonl`, all 24 trials had a recorded turn abort before release. In 22 of 24, the command then wrote `end` and exited 0. The two missing final markers were both early plain Esc submissions, 80 and 82 ms after the gate was observed. This sample establishes no universal timing threshold. Six of six Enter→Esc trials sent the note as a new task. Check actual processes and side effects independently whenever stopping matters.

### Direct rechecks

The [0.178.0 recheck](tui-recheck.jsonl) and the [0.180.0 subset](tui-180.jsonl) each cover nine direct cases twice. Four more messages typed before completion and submitted afterwards all started a second turn. Across the two rechecks, all four Enter submissions during an active tool stream closed that stream early. None of four no-input controls did. All eight commands in these stream cases finished once. Across all 36 rechecks, 34 had an observed final marker. One Escape case per build had no final marker. The two rechecks do not repeat the full matrix.
