# Compatibility

Measured on macOS 27.3 arm64, Python 3.9.6. Snapshot taken 25 December 2026. Runtime tests used fresh homes, synthetic files and scripted local model endpoints. No account-backed client test was run.

| Component | Observed | Boundary |
| --- | --- | --- |
| Codex CLI 0.178.0 and 0.180.0 | Dedicated local Unix app server, normal terminal UI over `--remote`, second terminal note, draft, duplicate, stale target, concurrent sessions. All 18 installed-CLI cases per version passed. | App server and CLI flags can change. Tested releases only. No shell profiles modified. |
| Existing Codex app server | A second client selected a local root turn by exact directory, thread and turn ID. Tested with private sockets on the two versions above, including a real nested runtime agent. | Only an accessible owner-controlled compatible socket. The default `--shared` path was not tested against a user's daemon. No implicit attachment to Desktop or private CLI. |
| Codex interactive session | Enter steered and Tab queued with the tested normal settings. A late submission could create a new turn. | Follow-up settings, client versions and Persistent mode can change the mapping. Check the visible action. |
| Project skill | Native skill picker, initial invocation and queue tested with a marker skill on CLI 0.178.0. Selected checks repeated on 0.180.0. The actual skill was read by integrated agents on request. | Mid-turn mention alone did not expand the marker skill. An agent may still open it on its own. |
| ChatGPT desktop app 26.1218.51550, build 48034 | Four command-line trials with its **bundled binary** 0.180.0-alpha.5.1. | No Desktop UI, private session, login or account test. Use native Steer or manual paste. |
| Claude Code 2.1.358 | 45 independent `--bare -p` trials against a local Messages fixture. | Different harness and case. No integration shipped. |
| Pi 1.12.0 | 12 RPC trials with synthetic Responses. | Different runtime and turn vocabulary. No integration shipped. |
| Linux, Windows, other Python runners, IDEs, remote sessions | No live support claim. | The standalone instructions can be adapted manually. |

Use [the CLI guide](usage.md) for private local sessions. Review [the trial data](experiments.md), [terminal probe](../lab/independent/TUI_PROBE.md), [two-terminal probe](../lab/independent/PRODUCT_PTY.md) and [compaction limits](compaction.md).

## Optional account-backed check

Only after a person explicitly opts into using their own account and normal quota, create a disposable project with a small sample CSV and a basic JSON Lines task. Use the same CLI version, settings and model in two fresh sessions. First send the README prompt in native Steer. In the second, launch through the dedicated CLI and add the same requirement. Make one note per session while a harmless blocking test is running. Stop after these two tasks, ten minutes total or the first approval, error or quota interruption. Do not retry, resume automatically or use private data.

Compare actual task completion, independent tests for each format, named evidence on return and what happens after editing a watched file. Record counts and timings only. Leave model-request arrival unknown unless the interface actually exposes it. Close the two sessions and remove the disposable files and local notes. No participant should share tokens or transcripts.
