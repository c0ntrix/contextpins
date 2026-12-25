# Fixed inputs for regrading

These are the final `subject.py` files from 32 synthetic coding exercises. Each file is named after its exercise ID. The four no-message controls deliberately lack functionality. The code is evidence for a comparison and has no role in the installed helper or skill.

To repeat all 64 original and 128 additional checks, first review the Python files in a trusted checkout. Run this from the repository root.

```sh
python3 -B -m lab.regrade
```

[The runner](../regrade.py) checks file contents against the [recorded digests](SHA256SUMS), checks IDs and results against the three original batches, and reports any disagreement with the [saved grades](../results/extended-32.jsonl). Each check runs the example in a fresh directory with your permissions. Hashes guard against accidental edits. They cannot establish trust in a checkout.

Expect 32/32 original goals, 28/32 additions and 120/128 additional checks. This replays the final implementations. Intermediate edits, timing, agent conversations and model decisions cannot be reconstructed from them.
