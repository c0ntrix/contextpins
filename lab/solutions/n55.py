import csv
import io
import json
import re


def version(): return 1


def _legacy_rows(lines):
    for row in csv.reader(lines, delimiter=";", strict=True):
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError("Expected a nonnegative amount with at most two decimals")
        units, fraction = match.groups(default="")
        yield account, int(units) * 100 + int(fraction.ljust(2, "0"))


def load(text):
    """Read UTF-8 JSON Lines or a legacy German Konto/Betrag export."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    lines = io.StringIO(text.lstrip("\ufeff").lstrip(), newline="")
    if lines.readline().strip() == "Konto;Betrag":
        return list(_legacy_rows(lines))

    lines.seek(0)
    pairs = []
    for line in lines:
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict) or not isinstance(record.get("account"), str):
            raise ValueError("Expected an account string")
        cents = record.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError("Expected nonnegative integer cents")
        pairs.append((record["account"], cents))
    return pairs
