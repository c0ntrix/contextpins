import csv
import io
import json
import re


def version(): return 1


def _legacy_rows(stream):
    rows = csv.reader(stream, delimiter=";", strict=True)
    if next(rows) != ["Konto", "Betrag"]:
        raise ValueError("Expected the Konto;Betrag header")
    for row in rows:
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        amount = amount.strip()
        if not re.fullmatch(r"[0-9]+(?:,[0-9]{1,2})?", amount):
            raise ValueError("Expected a nonnegative amount in whole cents")
        whole, _, fraction = amount.partition(",")
        yield account, int(whole) * 100 + int(fraction.ljust(2, "0"))


def load(text):
    """Load ordered (account, cents) pairs from UTF-8 JSON Lines or legacy CSV."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    text = text.removeprefix("\ufeff").lstrip()
    stream = io.StringIO(text, newline="")
    if text.startswith(("Konto;", '"Konto";')):
        try:
            return list(_legacy_rows(stream))
        except csv.Error as exc:
            raise ValueError("Invalid CSV") from exc

    pairs = []
    for line in stream:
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
