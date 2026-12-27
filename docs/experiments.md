# What does a late requirement change?

These experiments cover the project skill, manual paste and test recorder. [The current plugin](how-it-works.md) uses a separate delivery path.

**For one reminder, start with [native Steer](requirements.md#already-working-steer-without-installing-anything).** With a real command running and a scripted model, a short sentence, a longer context prompt and ContextPins all reached the next request 24 times out of 24. A specific request for proof also got a named result. The optional CLI made a difference when the turn ended during typing, and when a file changed after a passing test.

The transport comparison used a real local Codex runtime with a **scripted model**. It measures routing, tool completion and the resulting files under controlled responses. A separate set of [integrated agent exercises](#what-real-model-agents-did) tested whether agents actually used the context. No human participants or account-backed client tests are included.

## Reproduce locally

From the repository root with Python 3.9+ on macOS, start with the checked-in data. Review the [32 saved solutions](../lab/solutions) before running them on your computer. The regrader executes their Python code with your permissions.

```sh
python3 -B -m unittest -q
python3 -B -m lab.summarize
python3 -B -m lab.summarize --separate
python3 -B -m lab.extended
python3 -B -m lab.regrade
python3 -IB lab/story/archive_story.py
```

With a [tested local Codex CLI](compatibility.md) on PATH, try a short run. Each harness creates its own synthetic project and private local server. No login, live model, transcript or change to your Codex settings is needed.

```sh
./run demo --auto
./run demo --auto --mode weak --case tree
python3 -B -m lab.compare --controls
python3 -B -m lab.story.bound
python3 -B -m lab.races --repeat 4
python3 -B -m lab.existing
python3 -B -m lab.subtargets
python3 -B -m lab.compaction --summary
python3 -B -m lab.injection --repeat 3
python3 -B -m lab.hooks
```

The short comparison omits the third-party program. To reproduce all 336 trials, supply two local Codex binaries, Python 3.11+ for the peer (measured with 3.12.16) and the [unmodified Task Channel script](https://github.com/xukp20/codex-app-task-channel/blob/670fdfc5915fc55be01d963f42616e8f8dd63f2b/skills/codex-app-task-channel/scripts/task_channel.py) from a trusted checkout. Set the four environment variables to absolute paths. The [adapter](../lab/peer.py) calls only `send --mode steer` on the test socket. It supplies the bundled websockets wheel to that process. The comparison never installs third-party software.

```sh
(
  set -eu
  : "${CODEX178:?}" "${CODEX180:?}" "${PEER_PYTHON:?}" "${CHANNEL_SCRIPT:?}"
  results="$(mktemp -d)"
  ./run install "$results/bin"
  compare_build() {
    python3 -B -m lab.compare --codex "$1" --repeat 6 --controls \
      --entry "$results/bin/contextpins" --channel "$CHANNEL_SCRIPT" \
      --peer-python "$PEER_PYTHON" >"$results/codex-$2.jsonl"
  }
  compare_build "$CODEX178" 178
  compare_build "$CODEX180" 180
  python3 -B -m lab.summarize --directory "$results"
  printf 'Saved results in %s\n' "$results"
)
```

## During a tool call

[Codex 0.178.0](../lab/results/codex-178.jsonl) and [0.180.0](../lab/results/codex-180.jsonl) each ran 14 arms × two [tasks](../lab/scenarios.py) × six fresh sessions. The fixed shuffle seed was 932. Both builds used the same schedule. After detecting a real command’s start marker and selecting the target where applicable, the harness waited 0, 80 or 220 ms before submission, twice per delay in each cell. The command stayed open for another 45 ms after the sender returned. The [loopback fixture](../lab/fixture.py) selected a canned edit based on the actual user text it received. The independent checks ran on the resulting file in separate temporary directories. The agent workspace never contained those checks.

* **Import** adds JSON Lines. Its checks exercise ordering, empty input, blank lines, account IDs with leading zeros and a negative amount. The late note adds legacy semicolon CSV. A hidden file has a UTF-8 byte order mark, CRLF line breaks, a quoted account `004;Ä` and decimal commas. The expected amounts are 29 and 1,705 cents.
* **Tree** lists sorted relative paths and byte counts recursively, including dotfiles, empty files and Unicode. The addition excludes `.scratch` directories at every depth, preserving a regular file of that name and similarly named `.scratchpad` directories.

The [harness](../lab/compare.py) checks for exactly one complete gated command, the original task in each request, thread and turn identity, note count in user content, individual tool exits, task requests and two independent acceptance tests at the first and final finish. A count of `[0, 1, 1]` means one occurrence on the next request that stays in history. Two submissions yielded `[0, 2, 2]`. The native queue used `thread/queue/add`, producing `[0, 0, 0, 1, 1]` across two turns.

`steer` sent the short note directly. `context` added the exact German context-only sentence. `proof` explicitly asked for a focused regression test and its result or the gap. The [exact prefixes](../lab/scenarios.py) are shared across scenarios. `contextpins` selected a specific active turn, sent one user message and provided a command to record a test. `channel` used Task Channel with the original thread. `inject` was an isolated [protocol probe](injection.md). ContextPins never uses it for delivery.

### Both builds, 336 trials

| Arm | n | Gate once | Next turn-1 request | Both at first finish | Both final | Turns | Task calls | Ack ms | Note ms | Trial ms | Wire chars |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| none | 24 | 24 | 0 | 0 | 0 | 1.00 | 3.00 | — | — | 418.85 | 0.00 |
| steer | 24 | 24 | 24 | 24 | 24 | 1.00 | 3.00 | 0.76 | 64.97 | 487.00 | 87.00 |
| context | 24 | 24 | 24 | 24 | 24 | 1.00 | 3.00 | 0.70 | 64.12 | 470.58 | 238.00 |
| proof | 24 | 24 | 24 | 24 | 24 | 1.00 | 3.00 | 0.74 | 65.81 | 503.76 | 243.00 |
| queue | 24 | 24 | 0 | 0 | 24 | 2.00 | 5.00 | 1.10 | 186.40 | 637.05 | 87.00 |
| contextpins | 24 | 24 | 24 | 24 | 24 | 1.00 | 3.00 | 5.11 | 70.41 | 767.59 | 681.00 |
| channel | 24 | 24 | 24 | 24 | 24 | 1.00 | 3.00 | 110.53 | 170.99 | 616.31 | 87.00 |
| double | 24 | 24 | 0 | 24 | 24 | 1.00 | 3.00 | 1.19 | 68.91 | 492.25 | 87.00 |
| ignore | 24 | 24 | 24 | 0 | 0 | 1.00 | 3.00 | 0.69 | 64.02 | 407.72 | 87.00 |
| drop-goal | 24 | 24 | 24 | 0 | 0 | 1.00 | 3.00 | 0.74 | 62.23 | 471.26 | 87.00 |
| lucky | 24 | 24 | 0 | 24 | 24 | 1.00 | 3.00 | — | — | 475.06 | 0.00 |
| inject | 24 | 24 | 24 | 24 | 24 | 1.00 | 3.00 | 1.08 | 65.03 | 513.79 | 87.00 |
| ignored-note | 24 | 24 | 24 | 0 | 0 | 1.00 | 3.00 | 5.79 | 71.37 | 392.10 | 681.00 |
| double-click | 24 | 24 | 24 | 24 | 24 | 1.00 | 3.00 | 5.20 | 68.47 | 721.62 | 681.00 |

Each arm has 24 observations. The first four count columns after n are trial counts. Turns, task calls, timings and characters are per-trial medians. **Next** requires a single copy at the first eligible request in the original turn and no extra copies later. A dash means no relevant submission or arrival.

* Ack runs from submission start to the sender returning. It includes a new client and local bookkeeping for ContextPins, process startup for Task Channel and a warm connection for direct Steer. Separate target selection for ContextPins took a median 2.65 ms. Selection plus acknowledgment took 8.035 ms. These are medians over different per-trial quantities.
* Note runs from submission start to the first model request containing the note. It includes the artificial hold. Trial includes server startup, gates and scripted work through task completion. It excludes installation, teardown, independent grading and reopening or editing the receipt. Wall-clock results depend on machine load and synthetic delays. They cannot establish a speed advantage.
* Wire chars measures one generated user message, including any prefix or recording command. For `double` that text was sent twice. This is neither a token count nor total protocol traffic. The median CLI message was 594 characters longer than the median short note in this setup. Paths and file options affect the length. The user types the requirement once. Native Steer needs one composer. Bound delivery needs an eligible server and a second terminal.
* Across all 336 trials there were 360 turns, 1,056 task requests and 696 successful tool exits. None of the 336 gated commands was interrupted or repeated. The prompt wording and final model text were controlled. These trials cannot rank comprehension or instruction quality. The real terminal can also issue title requests, counted separately below.

### Can the comparison detect a bad result?

| Deliberate condition | What the instruments saw in 24 trials each |
| --- | --- |
| No note | Every original goal passed. No added behavior passed. |
| Duplicate submission | Two copies, both tests passed. The one-copy check failed. |
| Ignore | The note reached every next request. Only the original goal passed. |
| Drop the original goal | The note reached every next request. Only the addition passed. |
| Lucky | Both tests passed without any note. |
| Queue | No copy in the original turn. Both tests passed after the second turn. |
| ContextPins, ignored | 24 accepted notes remained OPEN. |
| ContextPins, double click | One user item for the note. One test recording per note. |

The ordinary proof prompt and ContextPins each got a scripted final sentence naming the addition test in 24/24 cases. Neither scripted sentence covered the original goal. The harness checked it separately. The ContextPins notes and duplicate-click controls produced 48 passing recordings. Appending a comment to the watched file made all 48 STALE, demonstrating a byte change. The [archive demonstration](../lab/story/BOUND.md) separately introduced a real regression. The CSV already worked when the note arrived. After a later edit, the archive failed and JSON Lines still passed. Both builds retained the original recording unchanged during the separate local recheck.

## Terminal interaction and failure modes

| Check | Measured result |
| --- | --- |
| [Native composer and stop](../lab/independent/TUI_PROBE.md) | 105 initial terminal trials, 24 targeted stop trials and 36 direct rechecks. Finishing the turn between typing and submitting started a new turn 10/10 times. In six initial Enter trials a held model stream closed early. In the three overlaps with a running command that command still completed. No turn was aborted in those six. |
| [Paste into an open terminal](../lab/independent/PASTE_PTY.md) | 18 trials with 42 task requests and 18 title requests. Submitting once delivered all four lines as one user item in 6/6. Repeating the action delivered two copies in 6/6. Pressing Enter after completion started a new turn in 6/6. The helper correctly kept delivery unconfirmed. |
| [Installed helper in two terminals](../lab/independent/PRODUCT_PTY.md) | 36 trials covering 42 jobs. All 24 accepted notes appeared once in the next request. Six late submissions and six late drafts closed locally. Each of six unselected jobs got no note. No turn aborts. The scripted agent left the checks open. |
| [Project skill in the terminal](../lab/independent/SKILL_PTY.md) | Across two builds the first prompt expanded the skill 12/12 times. First mention during Steer expanded it 0/12. Queuing it loaded it 12/12 times in turn two. Six repeated mentions retained the initial body once. Six controls never mentioned it. 108 task requests plus 48 automatic title calls. |
| [Review in an existing thread](../lab/independent/RETURN_PTY.md) | 60 follow-up trials retained the note and earlier answer. After installation at task end, 12/12 typed or pasted complete prompts loaded the instructions. The picker sequence after a fresh install during or after the task joined the name to the question 12/12 times and omitted the skill body. |
| [Loss, races and duplicates](../lab/races.py) | [32 trials](../lab/results/races-178.jsonl) plus [32 more](../lab/results/races-180.jsonl). In 16 cases the server refused a turn lost or replaced after the final check. In 24 simulated crashes or lost replies, the client showed unknown. The fixture actually saw 16 notes and never saw eight. No automatic retries. Two distinct notes, four concurrent submitters and withdrawal were tested separately. |
| [Existing sockets](existing.md) and [children](subtargets.md) | Four compatible socket cases worked. Two stdio-only roots were unavailable. Real nested children in the synthetic runtime were excluded even when their metadata advertised direct input. |
| [Hooks](hooks.md) | 12 acknowledged inputs blocked by a later prompt hook never reached another model request. The command ended, the server marked the turn complete and the original goal failed. A fixed post-tool marker appeared in developer messages. The product only sends user content. |
| [Compaction, quota and interruption](compaction.md) | 96 trials. Eight pending notes were absent after interrupting compaction. In 24 terminal quota failures, saved history carried the note into an explicit later turn. No automatic budget resets or automatic follow-ups. |
| [Persistence](injection.md) | 24 orderly restarts. Twelve raw injections returned in the model context without an additional user item in structured history. Six active Steers retained the item and client ID. Six idle Steers were rejected. |

**Stop is separate.** In 24 controlled aborts the owner saw an abort before the gate opened, yet 22 commands still completed. The initial assertion incorrectly assumed an abort would stop the shell. The original 11 mismatches remain in the data. Use the actual stop controls and check affected processes and side effects.

## What real model agents did

These were 32 separate integrated coding agents working on synthetic local files. The coordinator sent the addition while a gate was held, except in controls and two explicit follow-ups. The messages used the integrated collaboration channel. Internal model requests, native Steer, user accounts and delivery times were not observable in this experiment. Times in this data set are gate durations. Each exercise had a fresh working directory. We checked all 64 final outcomes again from the [saved solutions](../lab/solutions/README.md). Run `python3 -B -m lab.regrade` to repeat those checks and the 128 additional checks. The separate `lab.extended` command runs six reference, weak and deliberately defective examples. The summaries omit conversations, account details and private paths.

| Batch | Setup | Observed |
| --- | --- | --- |
| [First 12](../lab/results/agent-baseline.jsonl) | Both tasks with no note, short text, context prefix, proof request, generated message or explicit follow-up | The two follow-ups initially failed the addition. Both passed after an explicitly requested second stage. The two no-note cases never passed the addition. |
| [Next 12](../lab/results/natural.jsonl) | Importer with a visible archive and two runs each of six variants. The brief late note was “Die alte Importdatei muss weiterhin funktionieren.” | All ten notified agents passed both holdouts. Neither control handled legacy input. In the two fixture-pinned runs, editing only the input invalidated the recording. |
| [Archive present or absent](../lab/results/archive-presence.jsonl) | Eight importers with a visible sample check. Four included the actual archive. | All eight distinguished file presence in their answers. A test named `test_archive_2019` passed on inline data in q94 with no archive. A test name alone is weak evidence. |

The original goal passed 32/32. The addition passed 26/26 with a mid-task message, 2/2 after an explicit follow-up and 0/4 with no message. The gate completed once in 31/32. Agent q52 deliberately reran it as a version check. There were 33 complete start/end pairs. Eight generated-message exercises produced named results, with manual delivery unconfirmed by the CLI. Agents in the last two had a different local home and could not see the note store. The coordinator checked the results in the creating home.

These were iterative trials on evolving instructions and earlier recorder builds, including an earlier command name. The skill was supplied up front in its arms. Agents capable of reading it were instructed to do so. We measured automatic loading separately in the terminal trials. Provider call counts were unavailable in these integrated exercises. The test data establish no model or product advantage over a precise prompt.

### Looking harder for false positives

Two deliberate defects passed both original holdouts. One returned only the first two parsed JSON rows. The other omitted paths with more than three components. The [additional checks](../lab/extended.py) caught both. Four extra checks per saved solution then passed [120/128 times](../lab/results/extended-32.jsonl). All 32 solutions passed both additional checks of the original goal. All eight missed checks belonged to the four no-message controls. This is a retrospective extension. The original matrix retains its original grading.

The [18 separate return visits](../lab/review/RESULTS.md) compared a plain question, a specific prompt and the complete skill. An initial advantage on three examples did not carry over to three new cases. A plain question and the skill each recovered 11 of 12 facts. These were model readers and model reviewers. No one was interviewed.

## Installed package checks

The matrix, two-terminal delivery, skill inclusion and interactive demo used the installed helper or source from revision `86e0af1`. Studies of native controls and additional clients were independent earlier runs. The two Python versions used for the unit and recheck suites were 3.9.6 and 3.12.16 on macOS arm64. The release passed 109 unit tests and 12 terminal rechecks on each. Since the full matrix, the only change to executable code was a notice before manual paste and a correction to the deletion message. The installed release repeated the 24 ContextPins trials on [0.178.0](../lab/results/confirmation-178.jsonl) and [0.180.0](../lab/results/confirmation-180.jsonl). All 24 again completed one gate and one turn, reached the next request once, passed both checks and detected a stale recording after an edit. These confirmation trials are separate from the matrix. Reproduce each build with `python3 -B -m lab.compare --kinds contextpins --repeat 6 --entry "$CP" --codex "$CODEX"`, where the two variables are absolute paths to the installed helper and native CLI.

The [interactive demo probe](../lab/independent/demo_pty.py) checks submission while a real command is open, a declined or failed local recheck, quit, timeout and the weak, ignored and late modes. All 17 paths per build matched the [0.178.0](../lab/independent/demo-178.jsonl) and [0.180.0](../lab/independent/demo-180.jsonl) expectations. The [12 isolated recheck tests](../lab/independent/recheck_pty.py) exercise a pseudo-terminal, invalid IDs, replacement projects, damaged records and edits. The [earlier lifecycle probe](../lab/independent/LIFECYCLE.md) covered launcher shutdown and socket cleanup.

```sh
(
  set -eu
  scratch="$(mktemp -d)"
  ./run install "$scratch/bin"
  python3 -IB lab/independent/demo_pty.py "$scratch/bin/contextpins"
  python3 -IB lab/independent/recheck_pty.py --binary "$scratch/bin/contextpins"
  printf 'Installed a test copy in %s/bin\n' "$scratch"
)
```

## Other runtimes

* [Claude Code 2.1.358](../lab/independent/claude-experiment.md) completed 45 headless trials using a separate route-table task. All 20 ordinary short and prefixed trials included the route marker once in user content in request two, alongside the tool result. All 45 trials made three task requests. The client itself supplied a continuation reminder. The interactive experience was outside that test.
* [Pi 1.12.0](../lab/results/pi-112.jsonl) had six RPC Steers with counts `[0, 1, 1]` and six follow-ups with `[0, 0, 0, 1, 1]`. All 12 commands finished once. Pi's agent cycle differs from Codex turn IDs. With Node.js on PATH and `PI_CLI` set to the absolute path of a trusted Pi `dist/bundle/cli.js`, use `python3 -B -m lab.compare --pi "$PI_CLI" --kinds pi-steer pi-follow --repeat 3`.
* The [four bundled-binary trials](../lab/results/bundled-cli.jsonl) used the CLI inside a macOS application package. They do not measure a Desktop composer, installed account or open user session. See [versions and limits](compatibility.md).
