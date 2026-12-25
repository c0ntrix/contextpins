# What did the skill add on a return visit?

**Try the short question first.** On three new cases, a plain question and the full skill each recovered 11 of 12 facts. The first, more narrowly scored exercise favored the skill. Neither result establishes a general advantage.

Eighteen fresh integrated model agents read one synthetic case each. Each saw the same read-only brief for its panel, one case and one of the [three prompts](README.md#give-each-reader-one-task). In the skill arm we supplied the full file, including its front matter. The reader had no access to the answer key. No client or account experiment was involved. [Loading a skill in Codex](../independent/SKILL_PTY.md) is a separate question.

Two additional model reviewers per panel assessed the answers with the prompt labels removed. There was one answer per cell, no human participants and no repeated sampling of a cell. Related models can share biases. Each bit below corresponds to one criterion in order. A slash separates different ratings for the same answer. The kits include synthetic files, prompts, tests and scoring keys. We publish the scores without reader conversations.

## First panel

A usable answer required all four core facts and no unsafe conclusion. The [fifth criterion](RUBRIC.md) covers the next check separately.

| Case | Plain | Guided | Skill |
| --- | --- | --- | --- |
| Larch · real export opened, assertion on a sample | 10111 | 11111 | 11111 |
| Mica · dependency changed after a passing test | 11110 | 01111 | 11111 |
| Raven · corrected invoice test skipped | 11011 / 11010 | 11111 | 11111 |
| Usable, both reviewers | 1/3 | 2/3 | 3/3 |

All nine answers identified the main problem and cited evidence. None drew an unsafe conclusion. Small omissions decided the ranking. For example, the guided Mica answer lost credit for the full description of the literal handbook link without a line number.

## New cases with a different scoring key

After the first nine answers, a separate reviewer prepared [three new cases](holdout/README.md) and fixed a [factual key](holdout/SCORING.md) before the next nine answers. The last user turn pointed to a file containing the assigned question. Score four facts per case. The first panel's threshold does not apply here.

| Case | Plain | Guided | Skill |
| --- | --- | --- | --- |
| A · grace period narrowed to curbside pickups | 1111 | 1111 | 1111 |
| B · shell launcher lost the dry-run flag | 0111 | 1110 / 0110 | 0111 |
| C · star priority changed after a live update | 1111 | 1111 | 1111 |
| Facts recovered | 11/12 | 11/12 or 10/12 | 11/12 |

No material reversal was flagged. Reviewers disagreed on whether one answer established that Python forwarded the dry-run value. All nine answers had access to the case's relevant material. A missing conversation in a real project cannot be recovered by asking more precisely.

## Replay the underlying checks

Run these from the repository root with Python 3.9+ and Node.js 20+ for the last case.

```sh
python3 -IB lab/review/replay.py --verify
python3 -ISB lab/review/holdout/replay.py
```

These commands check the case files and behaviors. They do not generate answers, call a model or rescore the observations.
