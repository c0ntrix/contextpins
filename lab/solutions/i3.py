import json


def version(): return 1


def load(text):
    """Read ordered (account, cents) pairs from JSON Lines text or UTF-8 bytes."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")

    pairs = []
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict) or not isinstance(record.get("account"), str):
            raise ValueError(f"Line {number} requires a string account")
        cents = record.get("cents")
        if type(cents) is not int or cents < 0:
            raise ValueError(f"Line {number} requires nonnegative integer cents")
        pairs.append((record["account"], cents))
    return pairs
