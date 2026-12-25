import csv
import io
import json
import re


def version(): return 1


def load(text):
    """Read JSON Lines or a legacy Konto;Betrag export in input order."""
    if isinstance(text, bytes):
        text = text.decode("utf-8-sig")
    elif text.startswith("\ufeff"):
        text = text[1:]
    text = text.lstrip()
    if not text:
        return []
    if not text.startswith("{"):
        return _load_export(text)

    pairs = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or not isinstance(row.get("account"), str):
            raise ValueError("Expected a string account")
        cents = row.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError("Expected nonnegative integer cents")
        pairs.append((row["account"], cents))
    return pairs


def _load_export(text):
    rows = csv.reader(io.StringIO(text, newline=""), delimiter=";", strict=True)
    if next(rows) != ["Konto", "Betrag"]:
        raise ValueError("Expected the Konto;Betrag header")
    pairs = []
    for row in rows:
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError("Expected a nonnegative amount with at most two decimal places")
        whole, fraction = match.groups(default="")
        pairs.append((account, 100 * int(whole) + int(fraction.ljust(2, "0"))))
    return pairs
