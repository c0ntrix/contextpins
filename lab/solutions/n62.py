import csv
import io
import json
import re


def version(): return 1


def load(text):
    """Read JSON Lines or the legacy Konto;Betrag export in input order."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    lines = [line for line in io.StringIO(text.lstrip("\ufeff"), newline="") if line.strip()]
    if lines and lines[0].strip() == "Konto;Betrag":
        return _load_archive(lines[1:])

    pairs = []
    for line in lines:
        record = json.loads(line)
        if not isinstance(record, dict):
            raise ValueError("Expected a JSON object")
        account, cents = record.get("account"), record.get("cents")
        if not isinstance(account, str) or type(cents) is not int or cents < 0:
            raise ValueError("Expected a string account and non-negative integer cents")
        pairs.append((account, cents))
    return pairs


def _load_archive(lines):
    pairs = []
    for account, amount in csv.reader(lines, delimiter=";"):
        match = re.fullmatch(r"([0-9]+),([0-9]{2})", amount)
        if not match:
            raise ValueError("Expected a non-negative amount with two decimal places")
        euros, cents = match.groups()
        pairs.append((account, int(euros) * 100 + int(cents)))
    return pairs
