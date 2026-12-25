import csv
import json
import re
from io import StringIO
from itertools import chain


def version(): return 1


def _archive_rows(lines):
    for account, amount in csv.reader(lines, delimiter=";"):
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError(f"Invalid Betrag: {amount!r}")
        units, fraction = match.groups(default="")
        yield account, int(units) * 100 + int(fraction.ljust(2, "0"))


def load(text):
    """Read JSON Lines or a legacy Konto;Betrag archive into account/cent pairs."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    lines = (line for line in StringIO(text.lstrip("\ufeff"), newline=None)
             if line.strip())
    first = next(lines, None)
    if first is None:
        return []
    if first.strip() == "Konto;Betrag":
        return list(_archive_rows(lines))

    rows = []
    for line in chain((first,), lines):
        record = json.loads(line)
        if not isinstance(record, dict) or not isinstance(record.get("account"), str):
            raise ValueError("Expected a string account")
        cents = record.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError("Expected nonnegative integer cents")
        rows.append((record["account"], cents))
    return rows
