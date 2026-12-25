import csv
import io
import json
import re


def version(): return 1


def _load_archive(source):
    pairs = []
    for row in csv.reader(source, delimiter=";"):
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+),([0-9]{2})", amount.strip())
        if not match:
            raise ValueError(f"Invalid archive amount: {amount!r}")
        euros, cents = match.groups()
        pairs.append((account, int(euros) * 100 + int(cents)))
    return pairs


def load(text):
    """Read UTF-8 JSON Lines or a legacy Konto;Betrag CSV into account/cents pairs."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    source = io.StringIO(text.lstrip("\ufeff").lstrip(), newline="")
    if source.readline().strip() == "Konto;Betrag":
        return _load_archive(source)

    source.seek(0)
    pairs = []
    for line in source:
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
