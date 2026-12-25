import csv
import io
import json
import re


def version(): return 1


def _legacy_rows(lines):
    rows = csv.reader(lines, delimiter=";", strict=True)
    if next(rows, None) != ["Konto", "Betrag"]:
        raise ValueError("Expected a Konto;Betrag header")
    for row in rows:
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError("Expected a nonnegative amount with at most two decimals")
        units, fraction = match.groups(default="")
        yield account, int(units) * 100 + int(fraction.ljust(2, "0"))


def load(text):
    """Read ordered (account, cents) pairs from UTF-8 JSON Lines or legacy CSV."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    text = text.removeprefix("\ufeff").lstrip()
    if not text:
        return []

    lines = io.StringIO(text, newline="")
    if not text.startswith("{"):
        try:
            return list(_legacy_rows(lines))
        except csv.Error as error:
            raise ValueError("Malformed legacy CSV") from error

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
