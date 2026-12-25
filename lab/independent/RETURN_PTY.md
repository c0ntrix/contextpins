# First use after a task finishes

Keep the original thread open. Install ContextPins in the same project from another terminal. Then paste the full question in Codex or type it with a **space** after the name.

```text
$contextpins What happened to my archive request?
```

We installed the skill after the task ended and typed or pasted the full prompt. All 12 review requests included the complete instructions without a restart. Each row combines three runs on Codex CLI 0.178.0 and three on 0.180.0.

| Installation | Action before submitting the question | Requests with the skill body |
|---|---|---:|
| Before launch | Type name and Space | 6/6 |
| During the command | Type name and Space | 6/6 |
| After completion | Type name and Space | 6/6 |
| After completion | Paste the full prompt | 6/6 |
| Never | Type name and Space | 0/6 |
| After completion | Ask without the name | 0/6 |
| Before launch | Try selecting the name with Enter | 6/6 |
| During the command | Try selecting the name with Enter | 0/6 |
| After completion | Try selecting the name with Enter | 0/6 |
| After completion | Try Enter and add a space before the question | 6/6 |

The picker trials type the name, press Enter, then paste the question. With a fresh install during or after the task, Enter did not register a selection. The resulting text began `$contextpinsWhat`. The catalog listed the file, but the request omitted its instructions. Adding the missing space restored expansion.

## What the probe checked

The TUI starts with the JSON Lines task from the [README](../../README.md), without a skill mention. While a command waits, Enter sends the archive example as plain text. The probe waits for the recorded `task_complete` event before asking the question. In all 60 trials the command finished once. No extra turn started until the question opened turn two in the same thread.

Counts cover the initial request, the request after the command and the review request, in order. The original goal (`base`) appeared in all three. The archive example (`user_hits`) appeared in the last two with one user item ID. The prior answer appeared only in the review request. The full instructions after front matter (`body`) and named wrapper (`skill_tags`) appeared together, at most once and only in that request.

This checks automatic inclusion. The [loopback model](TUI_PROBE.md) gives a scripted reply. It cannot show whether a live model will honor the read-only request, assess the tests correctly or recover missing history.

## Reproduce

Run from the repository root with POSIX PTYs, Python 3.9+ and the chosen Codex CLI on PATH.

```sh
python3 -IB lab/independent/return_pty.py --repeat 3 > return-pty.jsonl
```

The [probe](return_pty.py) checks both installed files byte for byte. It waits 0.12, 0.6 or 4 seconds after completion or the later install before composing the question. It exits nonzero on a mismatch. See the [0.178.0](return-pty-178.jsonl) and [0.180.0](return-pty-180.jsonl) records.
