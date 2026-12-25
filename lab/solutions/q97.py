import csv
import io
import json
import re


def version(): return 1


def _legacy_cents(amount):
    match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
    if not match:
        raise ValueError(f"Invalid nonnegative amount: {amount!r}")
    whole, fraction = match.groups(default="")
    return int(whole) * 100 + int(fraction.ljust(2, "0"))


def load(text):
    """Read JSON Lines or a legacy Konto;Betrag export in input order."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    lines = io.StringIO(text.removeprefix("\ufeff").lstrip(), newline="")
    pairs = []
    if lines.readline().strip() == "Konto;Betrag":
        for row in csv.reader(lines, delimiter=";"):
            if not row or (len(row) == 1 and not row[0].strip()):
                continue
            account, amount = row
            pairs.append((account, _legacy_cents(amount)))
        return pairs

    lines.seek(0)
    for line in lines:
        if not line.strip():
            continue
        record = json.loads(line)
        account, cents = record["account"], record["cents"]
        if not isinstance(account, str) or type(cents) is not int or cents < 0:
            raise ValueError("Expected a string account and nonnegative integer cents")
        pairs.append((account, cents))
    return pairs
