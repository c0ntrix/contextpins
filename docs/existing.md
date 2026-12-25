# Existing local sessions

The probe starts a real Codex app server in a fresh temporary home and project. A scripted model on loopback asks Codex to run a command that waits for a release file. While that command is running, separate ContextPins processes list targets and try to send a note. The owner checks the thread and turn IDs against the model requests and counts user messages.

Run `python3 -B -m lab.existing` from the checkout. Use `--codex /path/to/codex` to select a release. The [0.178.0](../lab/results/existing-178.jsonl) and [0.180.0](../lab/results/existing-180.jsonl) runs on macOS gave the same results.

| Codex listener | ContextPins lookup | Result per release |
| --- | --- | --- |
| Default stdio | `--shared` | No socket. Exit 2, no saved note. |
| `--listen unix://` | `--shared` via `CODEX_HOME` | One matching turn, one accepted note. |
| `--listen unix://` | `--shared` via `$HOME/.codex` | One matching turn, one accepted note. |

Both Unix trials let Codex choose `app-server-control/app-server-control.sock`. The server always had an explicit temporary `CODEX_HOME`. In the fallback trial only the helper omitted that variable. The explicit `--socket` target matched. Omitting `--shared` or running from a child directory returned no targets and rejected the same key. Completed turns disappeared.

Each accepted note appeared once in the next model request and remained in the following request. The `copies` array counts occurrences per request. All six commands that waited for release finished, with one turn per trial. A private stdio session offered no way to attach through this lookup. No installed daemon, Desktop session or account was tested.
