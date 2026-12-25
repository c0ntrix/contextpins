import csv
import io
import json
import re


def version(): return 1


def _legacy_rows(lines):
    reader = csv.reader(lines, delimiter=";", strict=True)
    if next(reader) != ["Konto", "Betrag"]:
        raise ValueError("Expected Konto;Betrag header")
    for row in reader:
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError("Expected a non-negative amount with at most two decimal places")
        whole, fraction = match.groups("")
        yield account, int(whole) * 100 + int(fraction.ljust(2, "0"))


def load(text):
    """Read UTF-8 JSON Lines or a legacy Konto;Betrag export in input order."""
    if isinstance(text, bytes):
        text = text.decode("utf-8-sig")
    text = text.removeprefix("\ufeff").lstrip()
    lines = io.StringIO(text, newline="")
    if text.startswith(("Konto;", '"Konto";')):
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
            raise ValueError("Expected non-negative integer cents")
        pairs.append((record["account"], cents))
    return pairs
