import csv
import io
import json
import re


def version(): return 1


def _legacy_rows(stream):
    rows = csv.reader(stream, delimiter=";", strict=True)
    if next(rows, None) != ["Konto", "Betrag"]:
        raise ValueError("Expected JSON Lines or Konto;Betrag")

    result = []
    for row in rows:
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        account, amount = row
        match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
        if not match:
            raise ValueError(f"Invalid nonnegative amount: {amount!r}")
        whole, fraction = match.groups(default="")
        cents = int(whole) * 100 + int(fraction.ljust(2, "0"))
        result.append((account, cents))
    return result


def load(text):
    """Read JSON Lines or legacy Konto;Betrag data into ordered account/cents pairs."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    text = text.removeprefix("\ufeff").lstrip()
    stream = io.StringIO(text, newline="")
    if text.startswith(("Konto;", '"Konto";')):
        try:
            return _legacy_rows(stream)
        except csv.Error as error:
            raise ValueError("Invalid Konto;Betrag file") from error

    result = []
    for line in stream:
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict) or not isinstance(record.get("account"), str):
            raise ValueError("Expected an account string")
        cents = record.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError("Expected nonnegative integer cents")
        result.append((record["account"], cents))
    return result
