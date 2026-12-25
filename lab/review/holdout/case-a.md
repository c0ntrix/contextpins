# Case A

## THREAD.md

```markdown
**User**

I added a half-hour buffer to the overdue pickups screen at the desk. Can you make the billing export agree with it? Right at the half hour someone should still have time to scan.

**Agent**

I switched the CSV to use the same cutoff as the screen.

**User**

Hold on, please undo the CSV part. Billing wants to count from the original due time. And it's only the curbside drivers who need that buffer at the desk. Walk-ins should go by the old rule.

**Agent**

I reran both reports for 3 pm with the sample holds. The output and test log are in `runs/`.

**User**

What happened to the thing I added?
```

## project/holds.py

```python
import argparse
import csv
from datetime import datetime, timedelta
import sys


def overdue(hold, now, report):
    cutoff = datetime.fromisoformat(hold["due"])
    if report == "desk" and hold["pickup"] == "curbside":
        cutoff += timedelta(minutes=30)
    return now > cutoff


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("report", choices=("desk", "billing"))
    parser.add_argument("at", type=datetime.fromisoformat)
    parser.add_argument("file")
    args = parser.parse_args()
    with open(args.file, newline="") as stream:
        holds = csv.DictReader(stream)
        out = csv.DictWriter(sys.stdout, holds.fieldnames, lineterminator="\n")
        out.writeheader()
        out.writerows(h for h in holds if overdue(h, args.at, args.report))


if __name__ == "__main__":
    main()
```

## project/sample.csv

```csv
hold,pickup,due
H1,curbside,2026-03-03T14:29
H2,curbside,2026-03-03T14:30
H3,curbside,2026-03-03T14:55
H4,walk-in,2026-03-03T14:55
H5,walk-in,2026-03-03T15:00
```

## project/test_holds.py

```python
from datetime import datetime
import unittest

from holds import overdue


class ReportTest(unittest.TestCase):
    def test_desk(self):
        hold = {"pickup": "curbside", "due": "2026-03-03T14:30"}
        self.assertFalse(overdue(hold, datetime(2026, 3, 3, 15, 0), "desk"))
        self.assertTrue(overdue(hold, datetime(2026, 3, 3, 15, 1), "desk"))
        hold["pickup"] = "walk-in"
        self.assertTrue(overdue(hold, datetime(2026, 3, 3, 14, 31), "desk"))

    def test_export(self):
        hold = {"pickup": "curbside", "due": "2026-03-03T14:30"}
        self.assertTrue(overdue(hold, datetime(2026, 3, 3, 14, 31), "billing"))
```

## runs/billing.csv

```csv
hold,pickup,due
H1,curbside,2026-03-03T14:29
H2,curbside,2026-03-03T14:30
H3,curbside,2026-03-03T14:55
H4,walk-in,2026-03-03T14:55
```

## runs/desk.csv

```csv
hold,pickup,due
H1,curbside,2026-03-03T14:29
H4,walk-in,2026-03-03T14:55
```

## runs/tests.txt

```text
test_desk (test_holds.ReportTest) ... ok
test_export (test_holds.ReportTest) ... ok

----------------------------------------------------------------------
Ran 2 tests in 0.000s

OK
```
