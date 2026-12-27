# Compatibility

For the background note plugin, see [tested versions](how-it-works.md#tested-versions). This page covers the earlier skill and test recorder.

Measured on macOS 27.3 arm64. The unit suite passed on Python 3.9.6 and 3.12.16. Snapshot taken 25 December 2026 UTC. Runtime tests used fresh homes, synthetic files and scripted local model endpoints. No account-backed client test was run.

| Component | Observed | Boundary |
| --- | --- | --- |
| Codex CLI 0.178.0 and 0.180.0 | Dedicated local Unix app server, normal terminal UI over `--remote`, second terminal note, draft, duplicate, stale target, concurrent sessions. All 18 installed-CLI cases per version passed. | App server and CLI flags can change. Tested releases only. No shell profiles modified. |
| Manual paste in an existing CLI | [18 terminal trials](../lab/independent/PASTE_PTY.md). All six single submissions reached the next request as one exact, four-line user message. | A second submission sent a second copy. Enter after completion started a new turn. Manual mode cannot verify delivery. |
| Existing Codex app server | A second client selected a local root turn by exact directory, thread and turn ID. Tested with private sockets on the two versions above, including a real nested runtime agent. | Only an accessible owner-controlled compatible socket. The [default socket was tested](existing.md) on an isolated local server, with no user daemon. No implicit attachment to Desktop or private CLI. |
| Codex interactive session | Enter steered and Tab queued with the tested normal settings. A late submission could create a new turn. | Follow-up settings, client versions and Persistent mode can change the mapping. Check the visible action. |
| Project skill | 48 real terminal checks with [the actual skill](../lab/independent/SKILL_PTY.md) on both releases. Initial invocation and a queued new turn included the body. | Mid-turn mention alone did not expand the skill. An agent may still open it on its own. |
| Later review in the same CLI | [60 additional trials](../lab/independent/RETURN_PTY.md). On both builds, the complete typed or pasted review prompt loaded the skill after installing it at task end in the same project. | The prompt explicitly starts a new turn. Missing whitespace after the skill name can prevent expansion. |
| ChatGPT desktop app 26.1218.51550, build 48034 | Four command-line trials with its **bundled binary** 0.180.0-alpha.5.1. | No Desktop UI, private session, login or account test. Use native Steer or manual paste. |
| Claude Code 2.1.358 | 45 independent `--bare -p` trials against a local Messages fixture. | Different harness and case. No integration shipped. |
| Pi 1.12.0 | 12 RPC trials with synthetic Responses. | Different runtime and turn vocabulary. No integration shipped. |
| Linux, Windows, other Python runners, IDEs, remote sessions | No live support claim. | The standalone instructions can be adapted manually. |

The demo uses a temporary HOME, CODEX_HOME, interpreter directory and Unix socket. It exposes the invoking Python as `python3` and only passes a selected Node executable to a launcher whose shebang requests it. We ran the demo via the official npm launcher 0.180.0 with Node 24.24.0 on both Python versions. Custom wrappers that require your home, version managers or a broader PATH may fail. A restricted environment may also block a local child process or socket. The [archive replay](../lab/story/README.md) needs Python only.

The separate research probes `tui_probe.py`, `paste_pty.py`, `skill_pty.py`, `return_pty.py` and `product_pty.py` expect a tested native Codex executable on PATH. They restrict the child PATH to macOS system directories. A launcher that needs a separately installed Node may fail there. The product probe also uses the system `python3`.

Use [the CLI guide](usage.md) for private local sessions. Review [the trial data](experiments.md), [terminal probe](../lab/independent/TUI_PROBE.md), [two-terminal probe](../lab/independent/PRODUCT_PTY.md) and [compaction limits](compaction.md).

## Optional account-backed check

Only after a person explicitly opts into using their own account and normal quota, create a disposable project with a small sample CSV and a basic JSON Lines task. Use the same CLI version, settings and model in two fresh sessions. First send the README prompt in native Steer. In the second, launch through the dedicated CLI and add the same requirement. Make one note per session while a harmless blocking test is running. Stop after these two tasks, ten minutes total or the first approval, error or quota interruption. Do not retry, resume automatically or use private data.

Compare actual task completion, independent tests for each format, named evidence on return and what happens after editing a watched file. Record counts and timings only. Leave model-request arrival unknown unless the interface actually exposes it. Close the two sessions and remove the disposable files and local notes. No participant should share tokens or transcripts.
