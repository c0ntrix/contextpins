"""One local unittest receipt per note. Only record() starts project code."""

import fcntl
import hashlib
import importlib
import inspect
import json
import math
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from typing import Optional
from uuid import UUID, uuid4

_MARKER = b"# AlsoKeep local receipts v1\n*\n"
_LIMIT = 65536
_TIMEOUT = 60
_OUTCOMES = ("pass", "fail", "skipped", "error", "empty")
# The installation path can be a directory or a zipapp. No project data
# enters the program text. -I excludes the working directory on startup.
_WORKER = """
import os, sys
sys.path.insert(0, sys.argv[1])
from alsokeep.evidence import _run_one
os.write(int(sys.argv[3]), _run_one(sys.argv[2]).encode('ascii'))
"""
_RESULTS = {
    "open": ("open", "No test recorded."),
    "pending": ("error", "Test started but no result was recorded."),
    "pass": ("pass", "One named test passed."),
    "fail": ("fail", "The named test failed."),
    "skipped": ("skipped", "The test was skipped or marked as an expected failure."),
    "error": ("error", "The test or its runner raised an error."),
    "timeout": ("error", "The test exceeded 60 seconds."),
    "empty": ("invalid", "The runner did not complete exactly the named test."),
    "invalid": ("invalid", "Cannot read a valid AlsoKeep receipt."),
    "wrong": ("invalid", "The recorded test or watched files do not match the pin."),
    "thread": ("invalid", "The recorded thread does not match the delivery."),
    "early": ("stale", "The test started before delivery."),
    "edited": ("stale", "The pinned test file changed before the run."),
    "test_drift": ("stale", "The test file changed or is unavailable."),
    "watch_drift": ("stale", "A watched file changed or is unavailable."),
}


def _report(result, test=None, watches=None, at=None):
    state, detail = _RESULTS[result]
    return dict(state=state, detail=detail, test=test, watches=watches or [], at=at)


def _uuid(value, version=None):
    if (
        not isinstance(value, str)
        or str(UUID(value)) != value
        or (version and UUID(value).version != version)
    ):
        raise ValueError("Expected a canonical UUID.")
    return value


def _module(test):
    parts = test.split(".") if isinstance(test, str) else []
    if len(parts) < 3 or not all(p.isidentifier() for p in parts) or not parts[-1].startswith("test"):
        raise ValueError("Use a single unittest name like tests.test_api.Case.test_method.")
    return "/".join(parts[:-2]) + ".py"


def _names(watches):
    if not isinstance(watches, list):
        raise ValueError("Expected a list of files.")
    for name in watches:
        if not isinstance(name, str) or not name.isprintable() or any(c in name for c in "\\*?[]"):
            raise ValueError("Use an explicit relative file name.")
        if any(part.lower() in ("", ".", "..", ".git", ".alsokeep") for part in name.split("/")):
            raise ValueError("Use a relative project file without traversal.")
    return sorted(set(watches))


def _file(root, name):
    path = root
    for part in name.split("/"):
        path = path / part
        if path.is_symlink():
            raise ValueError("Symlinks cannot be watched.")
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Expected a regular project file.")
    return path


def _digest(root, name):
    digest = hashlib.sha256()
    with _file(root, name).open("rb") as stream:
        for chunk in iter(lambda: stream.read(131072), b""):
            digest.update(chunk)
    return digest.hexdigest()


def make_pin(root: Path, test: Optional[str], watches: list[str]) -> dict:
    """Pin test content now. Watched implementation files may still change."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a project directory.")
    module = _module(test) if test is not None else None
    digest = _digest(root, module) if module else None
    names = _names(watches)
    for name in names:
        path = _file(root, name)
        if module and path.samefile(root / module):
            raise ValueError("Watch the implementation separately from the test.")
    return dict(test=test, watches=names, test_sha256=digest)


# Use a dedicated interpreter and result channel. An exit code, printed text,
# or a TestResult reporting zero failures cannot establish success by itself.
class _Result(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.successes = []

    def addSuccess(self, test):
        self.successes.append(test)


def _run_one(name):
    sys.path.insert(0, os.getcwd())
    # -B prevents writes but still accepts stale timestamp-based .pyc files.
    sys.pycache_prefix = str(Path.cwd() / ".alsokeep" / str(uuid4()))
    module, cls, method = name.rsplit(".", 2)
    loaded = importlib.import_module(module)
    if Path(loaded.__file__) != Path.cwd() / _module(name):
        return "empty"
    case = vars(loaded).get(cls)
    if (
        not isinstance(case, type)
        or not issubclass(case, unittest.TestCase)
        or case.__module__ != module
    ):
        return "empty"
    fn = vars(case).get(method)
    if not inspect.isfunction(fn) or fn.__module__ != module:
        return "empty"
    if inspect.isgeneratorfunction(fn) or inspect.isasyncgenfunction(fn):
        return "empty"
    if inspect.iscoroutinefunction(fn) and not issubclass(case, unittest.IsolatedAsyncioTestCase):
        return "empty"
    test = case(method)
    result = _Result()
    unittest.TestSuite([test]).run(result)
    if result.errors:
        return "error"
    if result.failures or result.unexpectedSuccesses:
        return "fail"
    if result.skipped or result.expectedFailures:
        return "skipped"
    if result.testsRun != 1 or len(result.successes) != 1 or result.successes[0] is not test:
        return "empty"
    return "pass" if test.id() == name else "empty"


def _run(root, test):
    install = str(Path(__file__).parents[1].resolve())
    with tempfile.TemporaryFile() as channel:
        try:
            child = subprocess.run(
                [sys.executable, "-I", "-B", "-c", _WORKER, install, test, str(channel.fileno())],
                cwd=root,
                pass_fds=(channel.fileno(),),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            return "timeout"
        channel.seek(0)
        outcome = channel.read(16).decode("ascii", "replace")
        if child.returncode or outcome not in _OUTCOMES:
            return "error"
        return outcome


def _private(path, directory=False):
    info = path.lstat()
    regular = (
        stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    )
    if not regular or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Expected a private AlsoKeep location.")
    return info.st_size


@contextmanager
def _receipt(root, note_id, create=False):
    """Lock briefly for publication or removal. Never hold a lock across a test."""
    _uuid(note_id, 4)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a project directory.")
    folder = root / ".alsokeep"
    marker = folder / ".gitignore"
    if create:
        try:
            folder.mkdir(mode=0o700)
        except FileExistsError:
            pass
        else:
            with os.fdopen(
                os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
            ) as stream:
                stream.write(_MARKER)
    try:
        _private(folder, directory=True)
    except FileNotFoundError:
        if create:
            raise
        yield None, None
        return
    if _private(marker) != len(_MARKER):
        raise ValueError("Unrecognized .alsokeep directory.")
    with marker.open("rb") as lock:
        if lock.read() != _MARKER:
            raise ValueError("Unrecognized .alsokeep directory.")
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = folder / (note_id + ".json")
        try:
            size = _private(path)
        except FileNotFoundError:
            data = None
        else:
            if size > _LIMIT:
                raise ValueError("Oversized receipt.")
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("alsokeep_v1") != note_id:
                raise ValueError("Unrecognized receipt.")
        yield path, data


def _write(path, data):
    raw = json.dumps(data, sort_keys=True).encode("ascii")
    if len(raw) > _LIMIT:
        raise ValueError("Too many watched files.")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(raw)
            stream.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def remove_receipt(root: Path, note_id: str) -> None:
    with _receipt(root, note_id) as (path, data):
        if data is not None:
            path.unlink()


def _drift(root, module, watches, hashes):
    for name in [module, *watches]:
        try:
            if _digest(root, name) == hashes[name]:
                continue
        except (OSError, ValueError):
            pass
        return "test_drift" if name == module else "watch_drift"
    return None


def record(root: Path, note_id: str, test: str, watches: list[str]) -> dict:
    """Run one test and write only the outcome, identity and content fingerprints."""
    module = _module(test)
    if not watches:
        raise ValueError("Watch at least one implementation file.")
    thread = os.environ.get("CODEX_THREAD_ID")
    if thread is not None:
        _uuid(thread)
    at = time.time()
    names = _names(watches)
    data = dict(alsokeep_v1=note_id, thread=thread, at=at, test=test, watches=names)
    pending = dict(data, result="pending", run=str(uuid4()))
    with _receipt(root, note_id, create=True) as (path, _):
        _write(path, pending)
    pin = make_pin(root, test, names)
    hashes = {module: pin["test_sha256"], **{n: _digest(root, n) for n in names}}
    result = _run(root, test)
    result = _drift(root, module, names, hashes) or result
    with _receipt(root, note_id) as (path, current):
        if current != pending:
            raise ValueError("This run was superseded or removed.")
        _write(path, dict(data, result=result, hashes=hashes))
    return _report(result, test, names, at)


def inspect_receipt(
    root: Path, note_id: str, pin: dict, thread: Optional[str], not_before: float
) -> dict:
    """Read and revalidate without importing project code or creating files."""
    try:
        with _receipt(root, note_id) as (_, data):
            if data is None:
                return _report("open", pin["test"], pin["watches"])
        test, names, at = data["test"], data["watches"], data["at"]
        module = _module(test)
        if not names or names != _names(names) or module in names:
            return _report("invalid")
        if type(at) is not float or not math.isfinite(at) or not 0 < at <= time.time():
            return _report("invalid")
        if data["thread"] is not None:
            _uuid(data["thread"])
        result = data["result"]
        if result not in (*_OUTCOMES, "timeout", "pending", "test_drift", "watch_drift"):
            return _report("invalid")
        if thread is not None and thread != data["thread"]:
            result = "thread"
        elif at < not_before:
            result = "early"
        elif (pin["test"] and test != pin["test"]) or (pin["watches"] and names != pin["watches"]):
            result = "wrong"
        elif result != "pending":
            hashes = data["hashes"]
            if not isinstance(hashes, dict) or set(hashes) != {module, *names}:
                return _report("invalid")
            if pin["test"] and hashes[module] != pin["test_sha256"]:
                result = "edited"
            else:
                result = _drift(root, module, names, hashes) or result
        return _report(result, test, names, at)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return _report("invalid")
