import csv
import io
import json
import re


def version(): return 1


def _legacy_rows(text):
    rows = csv.reader(io.StringIO(text, newline=""), delimiter=";", strict=True)
    next(rows)  # Konto;Betrag
    for row in rows:
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError(f"Invalid nonnegative Betrag: {amount!r}")
        units, fraction = match.groups(default="")
        yield account, int(units) * 100 + int(fraction.ljust(2, "0"))


def load(text):
    """Read UTF-8 JSON Lines or a legacy Konto;Betrag export in input order."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    text = text.removeprefix("\ufeff").lstrip()
    if text.partition("\n")[0].strip() == "Konto;Betrag":
        return list(_legacy_rows(text))

    pairs = []
    for line in io.StringIO(text, newline=None):
        if not line.strip():
            continue
        entry = json.loads(line)
        if not isinstance(entry, dict) or not isinstance(entry.get("account"), str):
            raise ValueError("account must be a string")
        cents = entry.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError("cents must be a nonnegative integer")
        pairs.append((entry["account"], cents))
    return pairs
