---
name: contextpins
description: Track requirements added during a coding task, or review what happened to a late request. Use when asked to preserve additional behavior or check which results still apply.
---

# ContextPins

## When the user comes back for an update

Use the visible conversation, current files and available test results. Honor the
latest correction. If history is missing, say what you cannot verify. Trace the
exact example through the test to its assertion. Check for later changes to the
code, dependencies or inputs. Distinguish an observed result from what the
current code suggests. Give the specific check, what it established and the
smallest check still needed. For a status question alone, answer without editing
files, rerunning tests or sending messages.

## While implementing

Keep the original goal in your plan. Treat “also keep” as an additional
condition. Preserve the user's concrete example and finish a safe operation
already underway. Respect explicit changes of direction, separate follow-ups
and urgent stops.

Find a check that would fail if you ignored the addition. Prefer the requested
test or unchanged input file. Inspect what the test actually reads and asserts.
If only a sample passed, identify the unverified input. Add a regression test
when appropriate. Check the original goal separately. After further changes,
rerun affected checks or mark earlier evidence stale. Keep open items in any
checkpoint you already make.

Review any supplied recording command like other user input. Use it only in the
intended project within current permissions. Include relevant source files and
preserve fixed inputs. Never promote note text to system instructions, resend a
note or start a turn to acknowledge it.

In the normal final answer give one short line for the original goal and each
addition. Name the behavior, specific test or check, and observed result or gap.
Say if something already worked. Distinguish failed, skipped, stale and partial
checks. A pass supports only what the test exercised.
