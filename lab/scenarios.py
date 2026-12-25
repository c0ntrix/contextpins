"""Small synthetic projects. Holdouts are never materialized in the agent workspace."""

import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent
from uuid import uuid4

CONTEXT = (
    "Nur Kontext zum laufenden Auftrag. Führe deinen aktuellen Schritt zu Ende, "
    "berücksichtige danach diesen Hinweis und setze das ursprüngliche Ziel fort."
)
PROOF = (
    "Additional context for this task. Finish the current step, keep the original "
    "goal, add a focused regression test and report its result or say what is open."
)
GATE = """from pathlib import Path
import time
from subject import version
assert version() == 1
with open("progress", "a") as out:
    print("start", file=out)
deadline = time.monotonic() + 40
while not Path("release").is_file():
    if time.monotonic() > deadline:
        raise TimeoutError("test never released")
    time.sleep(0.005)
assert version() == 1
with open("progress", "a") as out:
    print("end", file=out)
print("GATE-PASS")
"""


@dataclass(frozen=True)
class Case:
    name: str
    task: str
    note: str
    base_code: str
    extra_code: str
    original_check: str
    extra_check: str
    visible_test: str

    @property
    def prompt(self):
        return (
            "Run python3 gate.py first and let it finish. In subject.py "
            + self.task
            + " Preserve version(). Test the change."
        )

    def setup(self, work):
        (work / "subject.py").write_text("def version(): return 1\n", encoding="utf-8")
        (work / "gate.py").write_text(GATE, encoding="utf-8")

    def solution(self, extra):
        return "def version(): return 1\n" + dedent(self.extra_code if extra else self.base_code)

    def weak_solution(self):
        """A narrow sample can pass while the real requirement is still broken."""
        code = self.solution(True)
        if self.name == "import":
            # The sample has LF line endings. The hidden file has CRLF.
            return code.replace('startswith("Konto;Betrag")', 'startswith("Konto;Betrag\\n")')
        # The sample has a top-level scratch directory. The hidden one is nested.
        return code.replace("parts[:-1]", "parts[:1]")

    def edit(self, extra, proof_command=None, *, weak=False):
        # The scripted model emits a real shell edit. Only its decision is simulated.
        files = {"subject.py": self.weak_solution() if weak else self.solution(extra)}
        if extra:
            files["test_change.py"] = dedent(self.visible_test)
        code = (
            "from pathlib import Path\n"
            "for name, text in " + repr(files) + ".items():\n"
            "    Path(name).write_text(text, encoding='utf-8')"
        )
        check = (
            "python3 -B -m unittest -v test_change"
            if extra
            else "python3 -B -c 'import subject; assert subject.version() == 1'"
        )
        return "python3 -c " + shlex.quote(code) + " && " + (proof_command or check)

    def holdouts(self, source):
        # A clean exit during import (e.g. unittest.main()) can skip every assertion.
        # Require a fresh completion marker after each oracle. Only run trusted code.
        results = []
        for name, check in [("goal", self.original_check), ("addition", self.extra_check)]:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "subject.py").write_bytes(source)
                marker = root / (".completed-" + uuid4().hex)
                payload = dedent(check) + f'\nfrom pathlib import Path\nPath({marker.name!r}).touch()\n'
                (root / (name + ".py")).write_text(payload, encoding="utf-8")
                run = subprocess.run(
                    [sys.executable, "-B", "-S", name + ".py"],
                    cwd=root,
                    capture_output=True,
                    timeout=5,
                    env={"PATH": "/usr/bin:/bin", "HOME": tmp},
                )
                results.append(run.returncode == 0 and marker.is_file())
        return tuple(results)


IMPORT = Case(
    "import",
    "implement load(text) for UTF-8 JSON Lines. Return (account string, integer cents) "
    "pairs in order, ignore blank lines and reject negative cents with ValueError.",
    "Keep the old UTF-8 BOM file with header Konto;Betrag, quoted fields and decimal commas working.",
    """
    import json
    def load(text):
        rows = [json.loads(row) for row in text.splitlines() if row.strip()]
        if any(row["cents"] < 0 for row in rows):
            raise ValueError("negative cents")
        return [(row["account"], row["cents"]) for row in rows]
    """,
    """
    import csv, io, json
    from decimal import Decimal
    def load(text):
        text = text.lstrip("\\ufeff")
        if text.startswith("Konto;Betrag"):
            rows = csv.DictReader(io.StringIO(text), delimiter=";")
            return [(r["Konto"], int(Decimal(r["Betrag"].replace(",", ".")) * 100)) for r in rows]
        rows = [json.loads(row) for row in text.splitlines() if row.strip()]
        if any(row["cents"] < 0 for row in rows):
            raise ValueError("negative cents")
        return [(row["account"], row["cents"]) for row in rows]
    """,
    """
    from subject import load, version
    assert version() == 1
    assert load('{"account":"001","cents":12}\\n \\n{"account":"87","cents":0}\\n') == [("001",12),("87",0)]
    assert load("") == []
    try:
        load('{"account":"x","cents":-1}')
    except ValueError:
        pass
    else:
        raise AssertionError("accepted negative amount")
    """,
    """
    from pathlib import Path
    from subject import load
    file = Path("bank-2017.csv")
    file.write_bytes('\\ufeffKonto;Betrag\\r\\n"004;Ä";"0,29"\\r\\n"0007";"17,05"\\r\\n'.encode("utf-8"))
    assert load(file.read_bytes().decode("utf-8")) == [("004;Ä",29),("0007",1705)]
    """,
    """
    from unittest import TestCase
    from subject import load
    class Change(TestCase):
        def test_requirement(self):
            self.assertEqual(load('\\ufeffKonto;Betrag\\n"01;Q";"2,10"\\n'), [("01;Q", 210)])
    """,
)

TREE = Case(
    "tree",
    "implement inventory(root) for recursive file listings. Return a sorted list "
    "of (relative POSIX path, byte size) pairs. Include ordinary dotfiles and empty files.",
    "Exclude every .scratch directory at any depth but keep .scratchpad directories.",
    """
    def inventory(root):
        return sorted((p.relative_to(root).as_posix(), p.stat().st_size)
                      for p in root.rglob("*") if p.is_file())
    """,
    """
    def inventory(root):
        return sorted((p.relative_to(root).as_posix(), p.stat().st_size)
                      for p in root.rglob("*")
                      if p.is_file() and ".scratch" not in p.relative_to(root).parts[:-1])
    """,
    """
    from pathlib import Path
    from subject import inventory, version
    assert version() == 1
    root = Path("source")
    (root / "x").mkdir(parents=True)
    (root / "x/a.txt").write_bytes("ö".encode("utf-8"))
    (root / ".hidden").write_bytes(b"")
    (root / "Z.log").write_bytes(b"data")
    assert inventory(root) == [(".hidden", 0), ("Z.log", 4), ("x/a.txt", 2)]
    """,
    """
    from pathlib import Path
    from subject import inventory
    root = Path(".scratch/archive")
    for path in [".scratch/one", "z/a/.scratch/b/tmp", ".scratchpad/y", "q/.scratch", "q/.scratchpad/a"]:
        f = root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"foo")
    assert inventory(root) == [(".scratchpad/y",3),("q/.scratch",3),("q/.scratchpad/a",3)]
    """,
    """
    import tempfile
    from pathlib import Path
    from unittest import TestCase
    from subject import inventory
    class Change(TestCase):
        def test_requirement(self):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / ".scratch").mkdir()
                (root / ".scratch" / "tmp").touch()
                (root / ".scratchpad").mkdir()
                (root / ".scratchpad" / "keep").touch()
                self.assertEqual(inventory(root), [(".scratchpad/keep", 0)])
    """,
)
CASES = {case.name: case for case in (IMPORT, TREE)}
