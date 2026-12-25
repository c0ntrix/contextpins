import csv
import json
import re
from io import StringIO


def version(): return 1


def _archive_rows(lines):
    pairs = []
    for row in csv.reader(lines, delimiter=";"):
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError("Expected a nonnegative amount with at most two decimal places")
        whole, fraction = match.groups("")
        pairs.append((account, int(whole) * 100 + int(fraction.ljust(2, "0"))))
    return pairs


def load(text):
    """Read account and cents pairs from JSON Lines or a Konto;Betrag archive."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    lines = StringIO(text.removeprefix("\ufeff"), newline="")
    pairs = []
    for line in lines:
        if not line.strip():
            continue
        if not pairs and line.strip() == "Konto;Betrag":
            return _archive_rows(lines)
        record = json.loads(line)
        if not isinstance(record, dict) or not isinstance(record.get("account"), str):
            raise ValueError("Expected a string account")
        cents = record.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError("Expected nonnegative integer cents")
        pairs.append((record["account"], cents))
    return pairs
