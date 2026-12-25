import csv
import io
import json
import re


def version(): return 1


def _load_archive(text):
    rows = csv.reader(io.StringIO(text, newline=""), delimiter=";", strict=True)
    if next(rows) != ["Konto", "Betrag"]:
        raise ValueError("Invalid archive header")

    result = []
    for row in rows:
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError("Expected a nonnegative amount with at most two decimal places")
        whole, fraction = match.groups(default="")
        cents = int(whole) * 100 + int(fraction.ljust(2, "0"))
        result.append((account, cents))
    return result


def load(text):
    """Read account and cent pairs from UTF-8 JSON Lines or a Konto;Betrag archive."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    text = text.removeprefix("\ufeff").lstrip()
    if text.startswith("Konto;Betrag"):
        return _load_archive(text)

    result = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        entry = json.loads(line)
        account, cents = entry["account"], entry["cents"]
        if not isinstance(account, str) or type(cents) is not int or cents < 0:
            raise ValueError("Expected a string account and nonnegative integer cents")
        result.append((account, cents))
    return result
