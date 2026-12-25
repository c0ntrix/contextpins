"""Re-run the two original and four retrospective holdouts on all 32 saved solutions.

Use only a trusted checkout. This runs the actual example Python modules with
your permissions. Separate processes and temporary folders do not sandbox code.
"""

import hashlib
import json
import re
from pathlib import Path

from .extended import extended
from .scenarios import CASES

HERE = Path(__file__).parent
SOLUTIONS = HERE / "solutions"


def read_rows(name):
    for line in (HERE / "results" / (name + ".jsonl")).read_text(encoding="utf-8").splitlines():
        yield json.loads(line)


def snapshots():
    """Validate all inputs and the two independent result files before executing any code."""
    original = {}
    for batch in ("agent-baseline", "natural", "archive-presence"):
        for row in read_rows(batch):
            key = row.get("name", row.get("id"))
            if key in original or not re.fullmatch(r"[it][0-9]|[nq][0-9]{2}", key):
                raise ValueError(f"Duplicate or invalid solution ID in {batch}")
            original[key] = (
                batch,
                row["case"],
                row.get("kind", row.get("variant")),
                row.get("oracles", row.get("goals")),
            )
    inputs = []
    manifest = []
    for row in read_rows("extended-32"):
        key = row["id"]
        description = (
            row["batch"],
            row["case"],
            row["kind"],
            [row["original_goal"], row["original_addition"]],
        )
        if original.pop(key, None) != description:
            raise ValueError(f"Inconsistent original results for {key}")
        path = SOLUTIONS / (key + ".py")
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular file for {key}")
        source = path.read_bytes()
        manifest.append(f"{hashlib.sha256(source).hexdigest()}  {path.name}")
        inputs.append((row, source))
    if original or len(inputs) != 32 or len({s for _, s in inputs}) != 32:
        raise ValueError("Expected 32 distinct final solutions")
    if sorted(manifest) != sorted((SOLUTIONS / "SHA256SUMS").read_text().splitlines()):
        raise ValueError("Saved code differs from the original snapshots")
    return inputs


def main():
    inputs = snapshots()
    goal = addition = passed = total = 0
    for row, source in inputs:
        case = CASES[row["case"]]
        start, late = case.holdouts(source)
        checks = extended(case.name, source)
        observed = {
            "original_goal": start,
            "original_addition": late,
            "extended_goal": all(v for k, v in checks.items() if k.startswith("goal_")),
            "extended_addition": all(v for k, v in checks.items() if k.startswith("addition_")),
            "checks": checks,
            "failed": [k for k, v in checks.items() if not v],
        }
        if any(row[k] != value for k, value in observed.items()):
            raise RuntimeError(f"Unexpected result for {row['id']}: {observed}")
        goal += start
        addition += late
        passed += sum(checks.values())
        total += len(checks)
        if not (start and late and all(checks.values())):
            print(row["id"], row["kind"], "expected misses", *observed["failed"])
    print(f"Original goal {goal}/{len(inputs)}, addition {addition}/{len(inputs)}")
    print(f"Retrospective checks {passed}/{total}. All outcomes match the saved rows.")


if __name__ == "__main__":
    main()
