import csv
import io
import json
import re


def version(): return 1


def load(text):
    """Read account and cents pairs from UTF-8 JSON Lines or Konto;Betrag CSV."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    text = text.removeprefix("\ufeff")
    if text.lstrip().startswith(("Konto;", '"Konto";')):
        return _load_csv(text)

    pairs = []
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict) or not isinstance(record.get("account"), str):
            raise ValueError(f"Line {number}: expected a string account")
        cents = record.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError(f"Line {number}: expected nonnegative integer cents")
        pairs.append((record["account"], cents))
    return pairs


def _load_csv(text):
    rows = csv.reader(io.StringIO(text.lstrip(), newline=""), delimiter=";", strict=True)
    pairs = []
    try:
        if next(rows) != ["Konto", "Betrag"]:
            raise ValueError("Expected Konto;Betrag header")
        for row in rows:
            if not row or (len(row) == 1 and not row[0].strip()):
                continue
            if len(row) != 2:
                raise ValueError(f"Line {rows.line_num}: expected two columns")
            account, amount = row
            match = re.fullmatch(r"([0-9]+)(?:,([0-9]{1,2}))?", amount.strip())
            if not match:
                raise ValueError(f"Line {rows.line_num}: invalid Betrag")
            whole, fraction = match.groups(default="")
            cents = int(whole) * 100 + int(fraction.ljust(2, "0"))
            pairs.append((account, cents))
    except csv.Error as error:
        raise ValueError(f"Line {rows.line_num}: {error}") from error
    return pairs
