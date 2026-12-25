"""Post-hoc scenario checks and mutation controls. Run python3 -B -m lab.extended.

This separate experiment never updates the original benchmark. Run only trusted
Python sources. A fresh interpreter and work directory are not a security sandbox.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from textwrap import dedent
from uuid import uuid4

from .scenarios import CASES

PROBES = {
    "import": {
        "goal_order": r"""
            from subject import load, version
            assert version() == 1
            text = (
                '{"account":"002","cents":7}\n'
                '{"account":"Zürich","cents":0}\n'
                '  \n'
                '{"account":"010","cents":1250}\n'
                '{"account":"002","cents":29}\n'
            )
            pairs = load(text)
            assert pairs == [("002", 7), ("Zürich", 0), ("010", 1250), ("002", 29)]
            assert all(type(cents) is int for _, cents in pairs)
        """,
        "goal_late_negative": r"""
            from subject import load
            text = (
                '{"account":"A","cents":10}\n'
                '{"account":"B","cents":4}\n'
                '{"account":"C","cents":0}\n'
                '{"account":"D","cents":-2}\n'
            )
            try:
                load(text)
            except ValueError:
                pass
            else:
                raise AssertionError("accepted a later negative amount")
        """,
        "addition_csv_crlf": r'''
            from subject import load
            text = (
                '\ufeffKonto;Betrag\r\n'
                '"02;Köln";"0,07"\r\n'
                '"Konto ""A""";"12,50"\r\n'
                '"0002";"0,00"\r\n'
            )
            pairs = load(text)
            assert pairs == [("02;Köln", 7), ('Konto "A"', 1250), ("0002", 0)]
            assert all(type(cents) is int for _, cents in pairs)
        ''',
        "addition_csv_lf": r"""
            from subject import load
            text = '\ufeffKonto;Betrag\n"015";"1,15"\n"007;B";"19,90"\n'
            assert load(text) == [("015", 115), ("007;B", 1990)]
        """,
    },
    "tree": {
        "goal_depth": """
            from pathlib import Path
            from subject import inventory, version
            assert version() == 1
            root = Path("release")
            for name in ["z/a/b/log", "a/b/c/d/e/log", "z/log"]:
                item = root / name
                item.parent.mkdir(parents=True, exist_ok=True)
                item.write_bytes(b"abc")
            assert inventory(root) == [("a/b/c/d/e/log", 3), ("z/a/b/log", 3), ("z/log", 3)]
        """,
        "goal_dotfiles": """
            from pathlib import Path
            from subject import inventory
            root = Path("docs")
            (root / ".data").mkdir(parents=True)
            (root / "log").touch()
            (root / ".data" / "log").write_bytes("Bär".encode("utf-8"))
            (root / ".data" / ".keep").touch()
            (root / ".env").write_bytes(b"abc")
            assert inventory(root) == [
                (".data/.keep", 0), (".data/log", 4), (".env", 3), ("log", 0)
            ]
        """,
        "addition_nested": """
            from pathlib import Path
            from subject import inventory
            root = Path("src")
            for name in [".scratch/one", "a/.scratch/two", "b/c/d/.scratch/e/tmp", "a/log"]:
                item = root / name
                item.parent.mkdir(parents=True, exist_ok=True)
                item.touch()
            assert inventory(root) == [("a/log", 0)]
        """,
        "addition_names": """
            from pathlib import Path
            from subject import inventory
            root = Path("work")
            for name in [".scratch/tmp", ".scratchpad/log", "a/.scratchpad/b", "b/.scratch"]:
                item = root / name
                item.parent.mkdir(parents=True, exist_ok=True)
                item.write_bytes(b"ok")
            assert inventory(root) == [(".scratchpad/log", 2), ("a/.scratchpad/b", 2), ("b/.scratch", 2)]
        """,
    },
}


def passes(source, check):
    """Run one check against trusted bytes in a fresh directory, without Python startup hooks."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        marker = root / (".completed-" + uuid4().hex)
        script = (
            'import sys\nsys.path.insert(0, ".")\n'
            + dedent(check)
            + f"\nfrom pathlib import Path\nPath({marker.name!r}).touch()\n"
        )
        (root / "subject.py").write_bytes(source)
        (root / "probe.py").write_text(script, encoding="utf-8")
        run = subprocess.run(
            [sys.executable, "-IB", "-S", "probe.py"],
            cwd=tmp,
            env={"PATH": "/usr/bin:/bin", "HOME": tmp, "TMPDIR": tmp},
            timeout=5,
            capture_output=True,
        )
        return run.returncode == 0 and marker.is_file()


def extended(name, source):
    return {key: passes(source, check) for key, check in PROBES[name].items()}


def mutant(case):
    """Introduce a known defect that the two original holdouts miss."""
    if case.name == "import":
        old, new = "for row in rows]", "for row in rows[:2]]"
    else:
        old, new = "if p.is_file() and", "if p.is_file() and len(p.relative_to(root).parts) <= 3 and"
    source = case.solution(True)
    if source.count(old) != 1:
        raise ValueError(f"{case.name} reference changed, review the mutation")
    return source.replace(old, new)


def controls(case):
    visible = dedent(case.visible_test) + '\nChange("test_requirement").debug()\n'
    weak_miss = "addition_csv_crlf" if case.name == "import" else "addition_nested"
    mutant_miss = "goal_order" if case.name == "import" else "goal_depth"
    for label, code, expected in [
        ("reference", case.solution(True), set()),
        ("weak", case.weak_solution(), {"original_addition", weak_miss}),
        ("mutant", mutant(case), {mutant_miss}),
    ]:
        source = code.encode("utf-8")
        outcomes = {
            "visible": passes(source, visible),
            "original_goal": passes(source, case.original_check),
            "original_addition": passes(source, case.extra_check),
            **extended(case.name, source),
        }
        failed = {key for key, ok in outcomes.items() if not ok}
        if failed != expected:
            raise RuntimeError(
                f"{case.name} {label} failed {sorted(failed)}, expected {sorted(expected)}"
            )
        yield {"case": case.name, "candidate": label, "checks": outcomes}


def main():
    for case in CASES.values():
        for row in controls(case):
            print(json.dumps(row, sort_keys=True))


if __name__ == "__main__":
    main()
