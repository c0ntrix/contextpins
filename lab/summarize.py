"""Recompute the evidence tables from local synthetic records without a running client."""

import argparse
import json
from collections import Counter
from itertools import product
from math import isfinite
from pathlib import Path
from statistics import median

from .compare import DEFAULT, FAULTS, PRODUCT, check
from .scenarios import CASES, CONTEXT, PROOF

HERE = Path(__file__).resolve().parent
BUILDS = ("178", "180")
KINDS = (*DEFAULT, "channel", *FAULTS)


def require(ok, label):
    if not ok:
        raise ValueError(label)


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def audit(rows, repeat, build=None):
    expected = Counter(product(KINDS, CASES, range(repeat)))
    seen = Counter((r["kind"], r["case"], r["repeat"]) for r in rows)
    require(expected == seen, "Incomplete design or duplicate trial")
    for row in rows:
        kind = row["kind"]
        if build is not None:
            require(row.get("codex") == f"0.{build}.0", "Server version differs from filename")
        require(not row["problems"], f"{kind} has a recorded failure")
        require(not check(row), f"{kind} failed checks {check(row)}")
        require(row["offset_ms"] == (0, 80, 220)[row["repeat"] % 3], "offset")
        sends = 0 if kind in ("none", "lucky") else 2 if kind == "double" else 1
        require(row["accepts"] == [True] * sends, f"{kind} acknowledgments")
        require(row["explicit_result"] == (kind in ("proof", "contextpins", "double-click")), "summary")
        for field in ("note_ms", "ack_ms", "elapsed_ms", "release_to_next_ms", "selection_ms"):
            expected_value = (
                kind in PRODUCT
                if field == "selection_ms"
                else bool(sends)
                if field in ("note_ms", "ack_ms")
                else True
            )
            value = row[field]
            require(
                (type(value) in (int, float) and isfinite(value) and 0 <= value <= row["elapsed_ms"])
                if expected_value
                else value is None,
                f"{kind} invalid {field}",
            )
        # Request two follows the acknowledgment and the deliberate 45 ms hold.
        # All durations have been rounded independently to hundredths of a ms.
        floor = 45 + row["release_to_next_ms"]
        if sends:
            require(row["note_ms"] + 0.02 >= row["ack_ms"] + floor, "note before gate release")
            floor = row["note_ms"]
        floor += row["offset_ms"] + (row["selection_ms"] or 0)
        require(row["elapsed_ms"] + 0.02 >= floor, "trial shorter than its measured parts")
        require(all(present is True for present in row["goal_present"]), "original goal missing")
        prefix = {"context": CONTEXT + " ", "proof": PROOF + " "}.get(kind, "")
        length = len(prefix + CASES[row["case"]].note) if sends else 0
        require(row["note_chars"] == length, "note length")
        wire = row["wire_chars"]
        require(
            type(wire) is int and (wire > length if kind in PRODUCT else wire == length), "wire length"
        )
        if kind not in PRODUCT:
            require(row["receipt"] is None and row["after_edit"] is None, "foreign receipt")
        copies = row["copies"]
        first = next((i + 1 for i, c in enumerate(copies) if c), None)
        require(first == row["first"] and max(copies) == row["peak"], "copy summary")
        pattern = (
            [0, 0, 0, 1, 1]
            if kind == "queue"
            else [0, 0, 0]
            if kind in ("none", "lucky")
            else [0, 2, 2]
            if kind == "double"
            else [0, 1, 1]
        )
        require(copies == pattern, f"{kind} timing or duplication")
        require(
            row["turns_by_request"] == ([1, 1, 1, 2, 2] if kind == "queue" else [1, 1, 1]), "turn IDs"
        )
        items = 1 if kind in ("none", "lucky", "inject") else 3 if kind == "double" else 2
        require(row["user_items"] == items, "unexpected user item count")
        require(row["next_once"] == (pattern == [0, 1, 1]), "next-once summary")
        require(row["tool_exits"] == ([0, 0, 0] if kind == "queue" else [0, 0]), "tool exits")
        require(row["streams_closed"] == 0 and row["auxiliary"] == 0, "extra activity")


def med(rows, field):
    values = [r[field] for r in rows if r[field] is not None]
    return f"{median(values):.2f}" if values else "—"


def print_table(rows):
    print(
        "| Arm | n | Gate once | Next turn-1 request | Both at first finish | Both final | Turns | Task calls | Ack ms | Note ms | Trial ms | Wire chars |"
    )
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for kind in KINDS:
        group = [r for r in rows if r["kind"] == kind]
        cols = [
            kind,
            len(group),
            sum(r["step"] == ["start", "end"] for r in group),
            sum(r["next_once"] for r in group),
            sum(r["first_goal"] and r["first_extra"] for r in group),
            sum(r["goal"] and r["extra"] for r in group),
            *[
                med(group, k)
                for k in ("turns", "calls", "ack_ms", "note_ms", "elapsed_ms", "wire_chars")
            ],
        ]
        print("| " + " | ".join(map(str, cols)) + " |")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=HERE / "results")
    parser.add_argument("--repeat", type=int, default=6)
    parser.add_argument("--separate", action="store_true")
    args = parser.parse_args()
    require(args.repeat > 0, "Use a positive repeat count")
    combined = []
    seen = set()
    for build in BUILDS:
        rows = read(args.directory / f"codex-{build}.jsonl")
        records = {
            json.dumps({k: v for k, v in row.items() if k != "codex"}, sort_keys=True)
            for row in rows
        }
        require(seen.isdisjoint(records), "Duplicate trial across builds")
        audit(rows, args.repeat, build)
        seen.update(records)
        combined.extend(rows)
        if args.separate:
            print(f"\n### 0.{build}.0\n")
            print_table(rows)
    print(f"\n### Both builds, {len(combined)} trials\n")
    print_table(combined)


if __name__ == "__main__":
    main()
