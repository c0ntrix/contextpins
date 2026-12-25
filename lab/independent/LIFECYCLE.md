# Dedicated launcher lifecycle

In an earlier beta build on macOS 27.3 arm64 with Python 3.9.6, the installed CLI ran in two PTYs against a private loopback Responses fixture. The launcher started a fresh Codex app server and its terminal UI. Each trial used isolated home, Codex state and working directories. Codex CLI 0.178.0 and 0.180.0 each ran 13 trials. [Redacted observations](lifecycle.jsonl) cover only the fixture.

| Scenario | Trials per version | Observed per version |
|---|---:|---|
| Send while running, then quit | 4 | Four accepted, each marker appeared once in the next task request |
| Submit after UI exit or launcher interruption | 7 | Seven local drafts, zero marker copies |
| Send a saved draft after interruption | 1 | Remained a draft, zero marker copies |
| Submit immediately after TERM, before launcher exit | 1 | Rejected once, zero marker copies |

All 26 trials ended with the owned server gone, both socket paths absent and an empty target list without warnings. Each had one turn. TERM and HUP shutdown took 1.515–1.562 seconds in these trials. The 24-character label appeared in the intended UI and target list in all 24 labeled trials. No marker request contained the label in a user message. The default socket aliases were 135 and 160 bytes, and custom paths were 341 ASCII bytes or 329 UTF-8 bytes including spaces. All resolved to 94-byte private sockets. State and session directories were mode 700. Sockets and note databases were mode 600.

Immediate submission races with shutdown. These two observations do not guarantee rejection. Acceptance only confirms a server acknowledgment. Forced process death or a different runtime can still leave files behind.

## Manual reproduction with the test harness

1. Use a disposable copy of the two-terminal probe in `lab/independent/product_pty.py` and its loopback fixture. Keep isolated `HOME`, `CODEX_HOME` and the local provider. For the default state test, omit `CONTEXTPINS_HOME` in both PTYs and point the probe’s server identity check at the temporary `$HOME/.local/state/contextpins/sessions/`. For a long path, set a private `CONTEXTPINS_HOME` outside the test project. The probe must match its own child server by test directory and PID.
2. Run `contextpins codex --label abcDEF-0123456789_HIJKLM` and start the synthetic task. Once its gated command starts, check `contextpins targets --json` against the known fixture thread and turn. Run `contextpins note` in the second PTY and type the marker without pressing Enter.
3. For ordinary delivery, press Enter, release the fixture, wait for task completion, then type `/quit` in the Codex UI. Repeat with no label, a label in the default home, and a label with long ASCII and Unicode paths.
4. For late entry, leave the input pending. In separate trials, finish the turn and quit, press Ctrl+C three times about 170 ms apart, or send SIGTERM or SIGHUP to the test **launcher** PID during the gated command. Also try TERM then TERM, HUP then TERM and TERM then INT about 45 ms apart. Wait for launcher exit before pressing Enter. In one more trial, explicitly save a draft before TERM and try `contextpins send ID` after exit.
5. For the shutdown race, send SIGTERM to the test launcher and immediately press Enter before waiting for exit. Read `contextpins status --json` and inspect the fixture’s request counts separately.
6. Before test cleanup, confirm the child server has exited, the original alias and resolved socket have disappeared, and `contextpins targets --json` returns `[]` without skipped-session warnings. Check the note text, original thread and turn and fixture counts. Do not send signals to any existing session.
