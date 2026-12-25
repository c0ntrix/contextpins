import csv
import io
import json
import re


def version(): return 1


def load(text):
    """Load UTF-8 JSON Lines or a legacy Konto/Betrag CSV export."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    text = text.removeprefix("\ufeff").lstrip()
    if not text:
        return []

    lines = io.StringIO(text, newline="")
    if not text.startswith("{"):
        return _load_csv(lines)

    pairs = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or not isinstance(row.get("account"), str):
            raise ValueError(f"Expected a string account on line {number}")
        cents = row.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError(f"Expected nonnegative integer cents on line {number}")
        pairs.append((row["account"], cents))
    return pairs


def _load_csv(lines):
    rows = csv.reader(lines, delimiter=";")
    if next(rows) != ["Konto", "Betrag"]:
        raise ValueError("Expected JSON Lines or a Konto;Betrag CSV header")

    pairs = []
    for row in rows:
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError(f"Invalid Betrag on line {rows.line_num}")
        whole, fraction = match.groups(default="")
        cents = int(whole) * 100 + int(fraction.ljust(2, "0"))
        pairs.append((account, cents))
    return pairs
