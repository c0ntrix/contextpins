# When Codex loads ContextPins

Select the skill or type `$contextpins` in the first prompt. While a command was running, Enter delivered the name and note in the current turn. Neither typing the name nor selecting it in the picker caused Codex to add the instructions at that point. Tab loaded them in a new turn.

## What reached the model

Each sequence counts occurrences per task request, including conversation history. The first request starts a gated shell command. The second follows its exit. Tab adds a third request for the queued turn.

| In the interactive composer | Literal `$contextpins` | Complete skill body | Turn with the note |
|---|---|---|---|
| Installed, never mentioned | 0, 0 | 0, 0 | 1 |
| First prompt, typed or picked | 1, 1 | 1, 1 | 1 |
| During command, typed or picked, then Enter | 0, 1 | 0, 0 | 1 |
| During command, typed or picked, then Tab | 0, 0, 1 | 0, 0, 1 | 2 |
| Typed at the start and again with Enter during the command | 1, 2 | 1, 1 | 1 |

When the body appeared in two requests, both used the same skill item ID. The developer catalog listed the file in every request, even without a mention. A separate automatic title request also contained the body when the first prompt invoked the skill.

## Reproduce

From the repository root with POSIX PTYs, Python 3.9+ and the chosen Codex CLI on PATH, run

```sh
python3 -IB lab/independent/skill_pty.py --repeat 3 > skill-pty.jsonl
```

The [0.178.0](skill-pty-178.jsonl) and [0.180.0](skill-pty-180.jsonl) records cover eight cases and three timing profiles per build. The probe exits nonzero on a mismatch. Each trial runs `run install-skill` in a fresh project and checks both files byte for byte. It opens an empty real TUI using the [isolated loopback fixture](TUI_PROBE.md). The probe types the name one character at a time, then uses Space for plain text or Enter for selection. It checks the temporary picker's usage record before cleanup.

`catalog` counts the skill path suffix in developer messages. In user messages, `mentions` counts the literal name, `body` the full instructions after front matter and `skill_tags` the named skill wrapper. `body_ids` counts distinct matching user item IDs. The scripted model never opens a file. These results measure automatic inclusion only. They cannot establish whether a live model will read or follow the skill, or how another client behaves.
