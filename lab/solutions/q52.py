import csv
import json
import re
from io import StringIO


def version(): return 1


def _load_archive(text):
    rows = csv.reader(StringIO(text), delimiter=";")
    next(rows)  # Konto;Betrag
    result = []
    for row in rows:
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError("Expected a nonnegative amount with at most two decimal places")
        whole, fraction = match.groups("")
        result.append((account, int(whole) * 100 + int(fraction.ljust(2, "0"))))
    return result


def load(text):
    """Read UTF-8 JSON Lines or a legacy Konto;Betrag export in input order."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    text = text.removeprefix("\ufeff").lstrip()
    if text.partition("\n")[0].strip() == "Konto;Betrag":
        return _load_archive(text)

    result = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict) or not isinstance(record.get("account"), str):
            raise ValueError("Expected a string account")
        cents = record.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError("Expected a nonnegative integer number of cents")
        result.append((record["account"], cents))
    return result
