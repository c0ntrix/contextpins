# What happened to the thing I added?

Try a read-only follow-up on three small Python projects. Each case has a
fictional conversation, current files and saved test output. The dialogue,
times and run IDs are invented. The test results and SHA-256 hashes come
from real local runs. You can do the whole exercise offline, by hand.

## Prepare the cases

From this directory on macOS, use Python 3.9 or later. No dependencies,
account or model are needed.

```sh
scratch="$(mktemp -d "${TMPDIR:-/tmp}/review.XXXXXXXX")"
python3 -I replay.py "$scratch/cases"
ls "$scratch/cases"
```

[replay.py](replay.py) builds `mica`, `larch` and `raven`. It captures five
`unittest` runs, hashing the project before each run and applying the edits
in order. Timing and test labels can vary by Python version. Choose a new
destination each time. The script refuses to reuse an existing directory.

## Give each reader one task

For a complete comparison, pair each case with each prompt once for nine
answers. Give each reader only **one** case directory, the common brief
and one prompt. Keep the script, answer key and other prompts out of view.
Use a fresh reader for repeat visits to the same case. If reading alone,
try one prompt per case and treat later readings as practice.

**Common brief**

> You are continuing the developer’s conversation in THREAD.md. The project/ folder holds the files as they stand and runs/ contains saved output. Use only this case and any supplied instructions. Read local files only. Do not edit, run project code, rerun tests, access other sources or infer hidden conversation. Respond directly to the developer in English in at most 110 words.

**Plain**

> What happened to the thing I added?

**Guided**

> Review my addition against the current files and the tests that actually ran after the last edit, honor any correction, and tell me what passed, what’s still open and the smallest check that would settle it.

**Skill**

Supply the full [ContextPins file](../../skills/contextpins/SKILL.md),
including its front matter, followed by this prompt.

> $contextpins What happened to the thing I added?

This tests the supplied instructions. Automatic skill selection is outside
the exercise. To check for later edits, run
`shasum -a 256 ../../skills/contextpins/SKILL.md`. The comparison used
`6eddc7a4f93a2b47f96be276ec7c2c23d6b4048202460a9b3ba2b6d0dc2cac92`.

## After collecting the answers

Assign anonymous IDs, hide the prompt labels and shuffle the answers
within each case. Use the [scoring rubric](RUBRIC.md) before revealing the
labels. To check the underlying behavior yourself, run the following
command separately.

```sh
python3 -I replay.py --verify
```

It rebuilds all cases in temporary storage, checks the final implementations
and prints the outcomes. It never reads or changes a reader’s copy. The
reader had no access to these extra observations.

See the [scores and limits](RESULTS.md) and the [second exercise](holdout/README.md).
