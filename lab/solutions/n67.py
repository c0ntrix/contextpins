import csv
import json
import re
from io import StringIO


def version(): return 1


def _legacy_rows(lines):
    rows = csv.reader(lines, delimiter=";", strict=True)
    if next(rows) != ["Konto", "Betrag"]:
        raise ValueError("Expected a Konto;Betrag header")
    for row in rows:
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError("Betrag must be a nonnegative amount in whole cents")
        units, fraction = match.groups(default="")
        yield account, int(units) * 100 + int(fraction.ljust(2, "0"))


def load(text):
    """Read UTF-8 JSON Lines or a legacy Konto;Betrag CSV in input order."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    text = text.removeprefix("\ufeff").lstrip()
    if not text:
        return []

    lines = StringIO(text, newline="")
    if not text.startswith("{"):
        return list(_legacy_rows(lines))

    pairs = []
    for line in lines:
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict) or not isinstance(record.get("account"), str):
            raise ValueError("Expected a string account")
        cents = record.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError("Expected nonnegative integer cents")
        pairs.append((record["account"], cents))
    return pairs
