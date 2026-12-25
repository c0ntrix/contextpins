import csv
import io
import json
import re


def version(): return 1


def _load_archive(stream):
    rows = []
    for row in csv.reader(stream, delimiter=";"):
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        # The archive stores whole currency units and two decimal digits.
        match = re.fullmatch(r"([0-9]+),([0-9]{2})", amount)
        if not match:
            raise ValueError(f"Invalid nonnegative Betrag: {amount!r}")
        rows.append((account, int(match[1]) * 100 + int(match[2])))
    return rows


def load(text):
    """Read UTF-8 JSON Lines or the legacy Konto/Betrag CSV in input order."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    stream = io.StringIO(text.removeprefix("\ufeff").lstrip(), newline="")
    if stream.readline().rstrip("\r\n") == "Konto;Betrag":
        return _load_archive(stream)

    stream.seek(0)
    rows = []
    for line in stream:
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict) or not isinstance(record.get("account"), str):
            raise ValueError("Expected a string account")
        cents = record.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError("Expected nonnegative integer cents")
        rows.append((record["account"], cents))
    return rows
