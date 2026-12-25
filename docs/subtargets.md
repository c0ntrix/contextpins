## Can a running child be selected?

Run `python3 -B -m lab.subtargets` from the source checkout. The probe accepts `--codex` for a local Codex binary and `--entry` for a Python launcher or installed zipapp. It needs a Codex build that exposes `multi_agent_v1.spawn_agent`. Each trial creates a fresh temporary home, Codex home, project, app server and private socket. A scripted Responses service on loopback requests the spawn and holds both model requests open. It refuses authentication headers and checks that the runtime reports analytics disabled. The check uses drafts only.

Five fresh runs on Codex 0.178.0 produced identical output in [the first result](../lab/results/subtargets-178.json). A [0.180.0 cross-check](../lab/results/subtargets-180.json) agreed. Both threads were loaded and active in the same project. Both advertised `canAcceptDirectInput=true`. Each had its own in-progress turn under the same root turn, and the child's spawn metadata identified the parent.

The server's default project listing already omitted the child. To check selection independently, the probe obtained the child's raw ID from `thread/loaded/list` and called `Client.target` directly. It returned no target for the child and matched the live parent. The CLI refused the child's raw ID and the key derived from its live metadata. Both attempts exited with code 2 and left no draft. The parent's key saved exactly one draft. Both turns then completed.

This covers local parent and child selection on the tested build. It measures neither note delivery nor model behavior. It makes no claim that Codex itself forbids other clients from addressing a child.
