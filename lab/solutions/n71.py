import json


def version(): return 1


def load(text):
    """Read ordered (account, cents) pairs from JSON Lines text or UTF-8 bytes."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")

    pairs = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        record = json.loads(line)
        account = record["account"]
        cents = record["cents"]
        if not isinstance(account, str):
            raise ValueError("account must be a string")
        if type(cents) is not int or cents < 0:
            raise ValueError("cents must be a nonnegative integer")
        pairs.append((account, cents))
    return pairs
