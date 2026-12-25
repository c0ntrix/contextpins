import csv
import io
import json
import re


def version(): return 1


def _load_archive(text):
    rows = csv.reader(io.StringIO(text, newline=""), delimiter=";")
    next(rows)  # Konto;Betrag
    pairs = []
    for row in rows:
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError(f"Invalid Betrag: {amount!r}")
        units, fraction = match.groups(default="")
        cents = int(units) * 100 + int(fraction.ljust(2, "0"))
        pairs.append((account, cents))
    return pairs


def load(text):
    """Load UTF-8 JSON Lines or a legacy Konto;Betrag archive."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    text = text.lstrip("\ufeff").lstrip()
    if text.partition("\n")[0].strip() == "Konto;Betrag":
        return _load_archive(text)

    pairs = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict) or not isinstance(record.get("account"), str):
            raise ValueError("Expected an account string")
        cents = record.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError("Expected non-negative integer cents")
        pairs.append((record["account"], cents))
    return pairs
