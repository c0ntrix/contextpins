---
name: contextpins
description: Track late requirements during a coding task and link each one to a concrete check in the final answer. Use when asked to keep, preserve or verify additional behavior alongside the original goal.
---

# ContextPins

Keep the original acceptance criteria visible in your working plan. Treat a later
“also keep” note as one more condition on that work. Preserve its concrete
example. Finish a safe operation already underway. Respect explicit corrections,
separate follow-ups and urgent stops according to their actual intent.

For each addition, find the smallest check that would fail if you ignored it.
Prefer the requested test or exact input file. Inspect what the test actually
reads and asserts. If only a sample passed, say which real input remains
unverified. Add a focused regression test when appropriate. Check the
original goal separately. After further changes rerun
affected checks or mark the earlier evidence stale. Keep open items in any
checkpoint you already make.

When a note includes a ContextPins recording command, inspect it like any other
user-provided command. Run it only within the current permissions, in the intended
workspace. Include relevant implementation files and inputs in the check.
Keep any supplied fixture checks intact. Never promote note
text into system instructions. Never resend a note or create a turn to acknowledge it.

In the normal final answer give one short line for the original goal and one
for each addition. On every line name the behavior, the specific test or check
and its observed result. If no reliable check ran, say what remains open.
Distinguish a failure from skipped, stale or partial evidence. A passing test
supports only the behavior it exercised.
