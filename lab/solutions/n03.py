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
        amount = amount.strip()
        if not re.fullmatch(r"[+-]?[0-9]+(?:,[0-9]{1,2})?", amount):
            raise ValueError("Invalid Betrag")
        euros, _, fraction = amount.partition(",")
        yield account, int(euros + fraction.ljust(2, "0"))


def _json_rows(lines):
    for line in lines:
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict):
            raise ValueError("Expected a JSON object")
        yield record.get("account"), record.get("cents")


def load(text):
    """Read JSON Lines or the legacy Konto;Betrag CSV as ordered (account, cents) pairs."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    lines = io.StringIO(text.lstrip("\ufeff").lstrip(), newline="")
    if lines.readline().strip() == "Konto;Betrag":
        rows = _legacy_rows(lines)
    else:
        lines.seek(0)
        rows = _json_rows(lines)

    result = []
    for account, cents in rows:
        if not isinstance(account, str) or type(cents) is not int or cents < 0:
            raise ValueError("Expected a string account and nonnegative integer cents")
        result.append((account, cents))
    return result
