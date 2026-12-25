import csv
import json
import re
from io import StringIO
from itertools import chain


def version(): return 1


def _load_legacy(lines):
    pairs = []
    for row in csv.reader(lines, delimiter=";"):
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError(f"Invalid Betrag: {amount!r}")
        units, fraction = match.groups("")
        cents = int(units) * 100 + int(fraction.ljust(2, "0"))
        pairs.append((account, cents))
    return pairs


def load(text):
    """Read ordered account and cents pairs from JSON Lines or Konto;Betrag CSV."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    lines = StringIO(text.removeprefix("\ufeff"), newline=None)
    first = next((line for line in lines if line.strip()), "")
    if first.strip() == "Konto;Betrag":
        return _load_legacy(lines)

    pairs = []
    for line in chain([first], lines):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict) or not isinstance(record.get("account"), str):
            raise ValueError("account must be a string")
        cents = record.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError("cents must be a nonnegative integer")
        pairs.append((record["account"], cents))
    return pairs
