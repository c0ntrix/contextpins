"""One local unittest receipt per note. Only record() starts project code."""

import ast
import fcntl
import functools
import gc
import hashlib
import importlib
import inspect
import json
import math
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tokenize
import unittest
import warnings
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from uuid import UUID, uuid4

_MARKER = b"# ContextPins local receipts v1\n*\n"
_LIMIT = 65536
_TIMEOUT = 60
_OUTCOMES = (
    "pass",
    "fail",
    "skipped",
    "error",
    "empty",
    "rebound",
    "shadow",
    "unawaited",
    "test_drift",
    "no_fixture",
)
_UNFINISHED = (
    "pending",
    "thread",
    "edited",
    "fixture_edited",
    "missing_file",
    "bad_input",
    "superseded",
)
# The installation path can be a directory or a zipapp. No project data
# enters the program text. -I excludes the working directory on startup.
_WORKER = """
import json, os, sys
sys.path.insert(0, sys.argv[1])
from contextpins.evidence import _run_one
outcome = _run_one(sys.argv[2], sys.argv[6:], sys.argv[4], json.loads(sys.argv[5]))
os.write(int(sys.argv[3]), outcome.encode('ascii'))
"""
_RESULTS = {
    "open": ("open", "No test recorded."),
    "pending": ("error", "No final result. The run may be in progress or interrupted."),
    "superseded": ("stale", "The original recording changed before launch. No local test ran."),
    "earlier": ("stale", "This local result belongs to an earlier or missing recording."),
    "pass": ("pass", "One named test passed. Only the test file and listed files are tracked."),
    "no_fixture": (
        "open",
        "The test passed. Python did not report a read-open request for every pinned input. Check the actual files.",
    ),
    "fail": ("fail", "The named test failed."),
    "skipped": ("skipped", "The test was skipped or marked as an expected failure."),
    "error": ("error", "The test or its runner raised an error."),
    "timeout": ("error", "The test exceeded 60 seconds."),
    "empty": ("invalid", "Check the test ID. One named method must finish once and return None."),
    "rebound": (
        "invalid",
        "Cannot verify the method binding. Use a direct test or unittest.mock.patch.",
    ),
    "shadow": ("invalid", "A module with the watched name loaded from another location."),
    "unawaited": ("invalid", "The test left a coroutine unawaited."),
    "changing": ("stale", "The receipt changed during inspection. Check again."),
    "invalid": ("invalid", "Cannot read a valid ContextPins receipt."),
    "wrong": ("invalid", "The recorded test or watched files do not match the pin."),
    "thread": ("invalid", "The recorded thread does not match the delivery."),
    "early": ("stale", "The test started before delivery."),
    "missing_file": ("stale", "A test, watched file or fixed input is missing. Check the paths."),
    "bad_input": (
        "invalid",
        "Use distinct regular files for the test, implementation and fixed inputs.",
    ),
    "edited": ("stale", "The pinned test file changed before the run."),
    "fixture_edited": ("stale", "A pinned input file changed before the run."),
    "test_drift": ("stale", "The test file changed or is unavailable."),
    "watch_drift": ("stale", "A watched file or pinned input changed or is unavailable."),
}


def display_name(value):
    """Distinguish delimiters and hidden characters without altering actual paths or test IDs."""
    text = str(value)
    if not text.isprintable():
        return json.dumps(text)
    if not text.isascii():
        return f"{json.dumps(text, ensure_ascii=False)} [{json.dumps(text)}]"
    if not text or text.strip() != text or any(c in text for c in ',"\\'):
        return json.dumps(text)
    return text


def display_names(names):
    return ", ".join(display_name(name) for name in names)


def _report(result, test=None, watches=None, at=None, changed=None):
    state, detail = _RESULTS[result]
    report = dict(state=state, detail=detail, test=test, watches=watches or [], at=at)
    if changed:
        report["changed_or_missing"] = changed
        report["detail"] = "Changed or unavailable  " + display_names(changed)
    return report


def _uuid(value, version=None):
    try:
        parsed = UUID(value) if isinstance(value, str) else None
    except ValueError:
        parsed = None
    if parsed is None or str(parsed) != value or (version and parsed.version != version):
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
        if any(part.lower() in ("", ".", "..", ".git", ".contextpins") for part in name.split("/")):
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


def check_definition(root, test):
    """Find a single explicit method without importing the project."""
    path = _file(root, _module(test))
    _, cls, method = test.rsplit(".", 2)
    try:
        tree = ast.parse(path.read_bytes(), filename=str(path))
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ValueError("Cannot parse the pinned test module.") from exc
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls]
    definitions = [
        n
        for node in classes
        for n in node.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == method
    ]
    aliases = any(
        isinstance(target, ast.Name) and target.id == method
        for node in classes
        for statement in node.body
        if isinstance(statement, ast.Assign)
        for target in statement.targets
    )
    if len(classes) > 1 or len(definitions) > 1 or aliases:
        raise ValueError("Ambiguous test. Define the named class and method only once.")
    if not definitions:
        raise ValueError("Test not found. Pin a method defined directly on a test class in that file.")
    node = definitions[0]
    first = node.decorator_list[0] if node.decorator_list else node
    return _module(test), first.lineno, node.end_lineno


def _separate_files(root, watches, fixtures):
    def key(name):
        info = _file(root, name).stat()
        return info.st_dev, info.st_ino

    fixed = {key(name) for name in fixtures}
    if fixed and any(key(name) in fixed for name in watches):
        raise ValueError("Use --fixture alone for a fixed input. Watch the implementation separately.")


def make_pin(root: Path, test: Optional[str], watches: list[str], fixtures=None) -> dict:
    """Pin test content now. Watched implementation files may still change."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a project directory.")
    module = _module(test) if test is not None else None
    digest = _digest(root, module) if module else None
    names = _names(watches)
    inputs = _names(fixtures or [])
    for name in [*names, *inputs]:
        path = _file(root, name)
        if module and path.samefile(root / module):
            raise ValueError("Watch the implementation separately from the test.")
    _separate_files(root, names, inputs)
    return dict(
        test=test,
        watches=names,
        test_sha256=digest,
        fixtures={name: _digest(root, name) for name in inputs},
    )


# Use a dedicated interpreter and result channel. An exit code, printed text,
# or a TestResult reporting zero failures cannot establish success by itself.
class _Result(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.successes = []

    def addSuccess(self, test):
        self.successes.append(test)


def _shadowed(root, watches):
    """Detect imported names that resolve to a different copy of a watched module."""
    for name in watches:
        if not name.endswith(".py"):
            continue
        parts = name[:-3].split("/")
        if parts[-1] == "__init__":
            parts.pop()
        keys = [".".join(parts)]
        if parts[:1] == ["src"]:
            keys.append(".".join(parts[1:]))
        for key in keys:
            loaded = sys.modules.get(key)
            if loaded is None:
                continue
            origin = getattr(loaded, "__file__", None)
            try:
                if not origin or not (root / name).samefile(origin):
                    return True
            except (OSError, ValueError, TypeError):
                # Builtins and modules inside a zipapp may have no regular file.
                return True
    return False


def _observe_inputs(root, fixtures):
    """Observe only pinned paths in this disposable worker. An open request is not a read."""
    missing = {str(root / name) for name in fixtures}

    def observe(event, args):
        if not missing or event != "open" or len(args) != 3:
            return
        path, mode, _flags = args
        # Ignore file descriptors, directory-relative os.open and write-only opens.
        if isinstance(path, (str, bytes)) and isinstance(mode, str) and mode.startswith("r"):
            try:
                candidate = os.path.abspath(os.fsdecode(path))
                # Lexical normalization of link/../file may name a different file.
                if candidate in missing and os.path.samefile(path, candidate):
                    missing.discard(candidate)
            except (OSError, ValueError):
                pass

    if missing:
        sys.addaudithook(observe)
    return missing


def _run_one(name, watches=(), test_sha256=None, fixtures=()):
    root = Path.cwd()
    # Watched files may have taken a while to hash. Check the test again
    # inside the worker, before adding the project to the import path.
    if test_sha256 and _digest(root, _module(name)) != test_sha256:
        return "test_drift"
    try:
        path, line, _ = check_definition(root, name)
    except ValueError:
        return "empty"
    sys.path.insert(0, str(root))
    # -B prevents writes but still accepts stale timestamp-based .pyc files.
    sys.pycache_prefix = str(root / ".contextpins" / str(uuid4()))
    module, cls, method = name.rsplit(".", 2)
    loaded = importlib.import_module(module)
    if Path(loaded.__file__) != root / _module(name):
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
    # A test ID is a lookup key. An alias or a class decorator can bind that
    # key to another method even if the source contains exactly one definition.
    body = inspect.unwrap(fn)
    if (
        not inspect.isfunction(body)
        or body.__qualname__ != f"{cls}.{method}"
        or body.__code__.co_name != method
        or body.__code__.co_firstlineno != line
        or Path(body.__code__.co_filename) != root / path
    ):
        return "rebound"
    if inspect.isgeneratorfunction(body) or inspect.isasyncgenfunction(body):
        return "empty"
    if fn is not body and not getattr(fn, "__unittest_skip__", False):
        # A custom wrapper can swallow assertions or close an async method
        # without awaiting it. Support only the standard patch decorator here.
        from unittest.mock import patch

        wrapper = fn
        while wrapper is not body:
            inner = wrapper.__wrapped__
            if (
                not inspect.isfunction(inner)
                or wrapper.__code__.co_filename != patch.__code__.co_filename
                or inspect.iscoroutinefunction(wrapper) != inspect.iscoroutinefunction(inner)
                or not any(obj is inner for obj in inspect.getclosurevars(wrapper).nonlocals.values())
            ):
                return "rebound"
            wrapper = inner
    if inspect.iscoroutinefunction(fn) and not issubclass(case, unittest.IsolatedAsyncioTestCase):
        return "empty"
    test = case(method)
    # unittest can report success for a non-None return (including a coroutine)
    # or for a custom run() that never called the named method.
    completed = []
    crashed = threading.Event()

    def finish(value):
        if inspect.iscoroutine(value):
            value.close()
        completed[-1] = value is None

    if inspect.iscoroutinefunction(fn):

        @functools.wraps(fn)
        async def checked():
            completed.append(False)
            import asyncio

            loop = asyncio.get_running_loop()
            if loop.get_exception_handler() is None:
                loop.set_exception_handler(lambda loop, context: crashed.set())
            finish(await fn(test))
    else:

        @functools.wraps(fn)
        def checked():
            completed.append(False)
            finish(fn(test))

    setattr(test, method, checked)
    result = _Result()
    # Do not let our hashes or a test module's top-level imports count as evidence.
    missing = _observe_inputs(root, fixtures)
    # This interpreter handles just one case. Count uncaught background errors
    # without persisting exception messages or other potentially sensitive text.
    threading.excepthook = lambda args: crashed.set()
    with warnings.catch_warnings(record=True) as seen:
        unittest.TestSuite([test]).run(result)
    missed = bool(missing)
    missing.clear()
    if result.errors:
        return "error"
    if result.failures or result.unexpectedSuccesses:
        return "fail"
    if result.skipped or result.expectedFailures:
        return "skipped"
    if result.testsRun != 1 or len(result.successes) != 1 or result.successes[0] is not test:
        return "empty"
    if completed != [True] or test.id() != name:
        return "empty"
    # An unawaited coroutine held by self may only warn when the case is collected.
    with warnings.catch_warnings(record=True) as deferred:
        test = result = None
        gc.collect()
    seen.extend(deferred)
    if crashed.is_set():
        return "error"
    # A coroutine object is truthy even when its assertion never executed.
    if any(
        issubclass(w.category, RuntimeWarning) and "was never awaited" in str(w.message) for w in seen
    ):
        return "unawaited"
    if _shadowed(root, set(watches).difference(fixtures)):
        return "shadow"
    return "no_fixture" if missed else "pass"


def _run(root, test, watches=(), test_sha256=None, fixtures=()):
    install = str(Path(__file__).parents[1].resolve())
    with tempfile.TemporaryFile() as channel:
        try:
            child = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    _WORKER,
                    install,
                    test,
                    str(channel.fileno()),
                    test_sha256 or "",
                    json.dumps(sorted(fixtures)),
                    *watches,
                ],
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
        raise ValueError("Expected a private ContextPins location.")
    return info.st_size


def initialize_receipts(folder):
    # The marker cannot itself coordinate two first writers until it exists.
    # Serialize only setup, without adopting an existing unmarked directory.
    marker = folder / ".gitignore"
    if marker.is_file() and _private(marker) == len(_MARKER):
        return  # _receipt still validates directory ownership and marker contents.
    fd = os.open(folder.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            folder.mkdir(mode=0o700)
        except FileExistsError:
            return
        with os.fdopen(os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
            stream.write(_MARKER)
    finally:
        os.close(fd)


def _unique_keys(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate receipt field.")
    return data


def _validate_receipt(data, uid, *, local=False):
    """Validate ownership and structure before reading, replacing or deleting a record."""
    if not isinstance(data, dict) or data.get("contextpins_v1") != uid:
        raise ValueError("Unrecognized receipt.")
    fields = {"contextpins_v1", "thread", "at", "test", "watches", "result"}
    error = "Damaged or unfamiliar receipt. Inspect .contextpins manually."
    if local:
        fields.update(("local_recheck", "recording_sha256"))
        if data.get("local_recheck") is not True or data.get("thread") is not None:
            raise ValueError("Expected a separate local recheck.")
        fingerprint = data.get("recording_sha256")
        if not isinstance(fingerprint, str) or not re.fullmatch("[0-9a-f]{64}", fingerprint):
            raise ValueError(error)
    if not fields.issubset(data):
        raise ValueError(error)
    result, names, when = data["result"], data["watches"], data["at"]
    if result not in (*_OUTCOMES, *_UNFINISHED, "watch_drift", "timeout"):
        raise ValueError(error)
    if type(when) is not float or not math.isfinite(when) or not 0 < when <= time.time():
        raise ValueError(error)
    if data["thread"] is not None:
        _uuid(data["thread"])
    module = _module(data["test"])
    if not names or names != _names(names):
        raise ValueError(error)
    if "fixture_checks" in data:
        fields.add("fixture_checks")
        fixed = data["fixture_checks"]
        if not fixed or fixed != _names(fixed) or not set(fixed) < set(names):
            raise ValueError(error)
    elif result in ("no_fixture", "fixture_edited"):
        raise ValueError(error)
    if result == "pending":
        fields.add("run")
        _uuid(data.get("run"), 4)
    elif result not in _UNFINISHED:
        fields.add("hashes")
        hashes = data.get("hashes")
        if (
            module in names
            or not isinstance(hashes, dict)
            or set(hashes) != {module, *names}
            or any(
                not isinstance(d, str) or not re.fullmatch("[0-9a-f]{64}", d) for d in hashes.values()
            )
        ):
            raise ValueError(error)
    if set(data) != fields:
        raise ValueError(error)


@contextmanager
def _receipt(root, note_id, create=False, *, storage=None):
    """Lock briefly for publication or removal. Never hold a lock across a test."""
    _uuid(note_id, 4)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a project directory.")
    folder = storage if storage is not None else root / ".contextpins"
    marker = folder / ".gitignore"
    if create and storage is None:
        initialize_receipts(folder)
    try:
        _private(folder, directory=True)
    except FileNotFoundError:
        if create:
            raise
        yield None, None
        return
    if _private(marker) != len(_MARKER):
        raise ValueError("Unrecognized .contextpins directory.")
    with marker.open("rb") as lock:
        if lock.read() != _MARKER:
            raise ValueError("Unrecognized .contextpins directory.")
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = folder / (note_id + ".json")
        try:
            size = _private(path)
        except FileNotFoundError:
            data = None
        else:
            try:
                if size > _LIMIT:
                    raise ValueError("Oversized receipt.")
                data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys)
                _validate_receipt(data, note_id, local=storage is not None)
            except (ValueError, RecursionError):
                location = ".contextpins" if storage is None else "the private rechecks directory"
                message = f"Invalid receipt. Inspect {path.name} in {location} manually."
                raise ValueError(message) from None
        yield path, data


def _recording_key(data):
    """Include the run time, outcome, method and scope, even when no file changed."""
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode("ascii")).hexdigest()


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


def remove_receipt(root: Path, note_id: str, *, storage=None) -> None:
    with _receipt(root, note_id, storage=storage) as (path, data):
        if data is not None:
            path.unlink()


@contextmanager
def reserve_recheck(root, note_id):
    """Prevent overlapping local runs on the same recorded test without a lock file."""
    with _receipt(root, note_id) as (path, data):
        if not data:
            raise ValueError("The original recording is unavailable.")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("A local recheck is already running for this recording.") from None
        yield
    finally:
        os.close(fd)


def _drift(root, module, watches, hashes, changed=None):
    result = None
    for name in [module, *watches]:
        try:
            if _digest(root, name) == hashes[name]:
                continue
        except (OSError, ValueError):
            pass
        result = result or ("test_drift" if name == module else "watch_drift")
        if changed is None:
            break
        changed.append(name)
    return result


@dataclass(frozen=True)
class Recheck:
    storage: Path
    pin: dict
    original: dict
    reviewed: dict
    previous: Optional[dict]
    location: tuple


def preview_lines(root, plan):
    """Return a bounded method excerpt only when explicitly requested."""
    name, start, end = plan.location
    if _digest(root, name) != plan.pin["test_sha256"]:
        raise ValueError("The test changed during review. No test ran.")
    with tokenize.open(_file(root, name)) as source:
        for number, line in enumerate(source, 1):
            if number > end:
                break
            if number < start:
                continue
            if number >= start + 32:
                yield "     …   More lines in the file."
                break
            line = line.rstrip().expandtabs(4)
            if len(line) > 160:
                line = line[:160] + " …"
            yield f"{number:6}  {line}"


def record(
    root: Path,
    note_id: str,
    test: str,
    watches: list[str],
    *,
    expected_thread: Optional[str] = None,
    expected_sha256: Optional[str] = None,
    expected_fixtures: Optional[dict] = None,
    recheck: Optional[Recheck] = None,
) -> dict:
    """Run one test and write only the outcome, identity and content fingerprints."""
    storage = recheck.storage if recheck is not None else None
    module = _module(test)
    if not watches:
        raise ValueError("Watch at least one implementation file.")
    if expected_thread is not None:
        _uuid(expected_thread)
    if expected_sha256 is not None and (
        not isinstance(expected_sha256, str) or not re.fullmatch("[0-9a-f]{64}", expected_sha256)
    ):
        raise ValueError("Expected a lowercase SHA-256 test fingerprint.")
    # A user-requested local recheck lives outside the project. It has no
    # Codex origin even if this terminal happens to inherit a thread ID.
    thread = os.environ.get("CODEX_THREAD_ID") if storage is None else None
    if thread is not None:
        try:
            _uuid(thread)
        except ValueError:
            if expected_thread is None:
                raise
            thread = None
    at = time.time()
    fixtures = expected_fixtures or {}
    if any(not isinstance(d, str) or not re.fullmatch("[0-9a-f]{64}", d) for d in fixtures.values()):
        raise ValueError("Expected SHA-256 fingerprints of the input files.")
    names = _names(watches + list(fixtures))
    if not set(names).difference(fixtures):
        raise ValueError("Watch the implementation separately from the input.")
    data = dict(contextpins_v1=note_id, thread=thread, at=at, test=test, watches=names)
    if storage is not None:
        data["local_recheck"] = True
        data["recording_sha256"] = _recording_key(recheck.original)
    if fixtures:
        data["fixture_checks"] = sorted(fixtures)
    pending = dict(data, result="pending", run=str(uuid4()))
    with _receipt(root, note_id, create=True, storage=storage) as (path, prior):
        if recheck and prior != recheck.previous:
            raise ValueError("A local recheck changed during review. No test ran.")
        _write(path, pending)
    problem = None
    changed = []
    try:
        if expected_thread is not None and thread != expected_thread:
            result = "thread"
        else:
            _separate_files(root, _names(watches), fixtures)
            pin = make_pin(root, test, names)
            if expected_sha256 is not None and pin["test_sha256"] != expected_sha256:
                result = "edited"
            else:
                hashes = {
                    module: pin["test_sha256"],
                    **{n: fixtures.get(n) or _digest(root, n) for n in names},
                }
                if recheck:
                    with _receipt(root, note_id) as (_, original):
                        superseded = original != recheck.original
                if recheck and superseded:
                    result = "superseded"
                elif any(_digest(root, n) != digest for n, digest in fixtures.items()):
                    result = "fixture_edited"
                elif recheck and any(hashes[n] != h for n, h in recheck.reviewed.items()):
                    hashes.update(recheck.reviewed)
                    result = "watch_drift"
                else:
                    result = _run(root, test, names, hashes[module], fixtures)
                if result not in _UNFINISHED:
                    result = _drift(root, module, names, hashes, changed) or result
                    data["hashes"] = hashes
    except FileNotFoundError:
        result = "missing_file"
    except ValueError as exc:
        result, problem = "bad_input", exc
    with _receipt(root, note_id, storage=storage) as (path, current):
        if current != pending:
            raise ValueError("This run was superseded or removed.")
        _write(path, dict(data, result=result))
    if problem is not None:
        raise problem
    if recheck and result != "superseded":
        with _receipt(root, note_id) as (_, current):
            if current != recheck.original:
                return _report("earlier", test, names, at)
    return _report(result, test, names, at, changed)


def inspect_receipt(
    root: Path, note_id: str, pin: dict, thread: Optional[str], not_before: float, *, storage=None
) -> Optional[dict]:
    """Read and revalidate without importing project code or creating files."""
    try:
        for _ in range(2):
            with _receipt(root, note_id, storage=storage) as (_, data):
                if data is None:
                    if storage is not None:
                        return None
                    return _report("open", pin["test"], pin["watches"])
            report = _inspect_snapshot(root, data, pin, thread, not_before)
            if storage is not None and report["state"] != "invalid":
                with _receipt(root, note_id) as (_, task):
                    if not task or _recording_key(task) != data["recording_sha256"]:
                        report = _report("earlier", data["test"], data["watches"], data["at"])
                        report["previous_state"] = _RESULTS[data["result"]][0]
                        report["detail"] += " Previous result " + report["previous_state"].upper() + "."
            # Hashing can take longer than a rerun. Do not return an obsolete
            # result or block writers while reading project files.
            with _receipt(root, note_id, storage=storage) as (_, current):
                if data == current:
                    return report
        return _report("changing", pin["test"], pin["watches"])
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return _report("invalid")


def _inspect_snapshot(root, data, pin, thread, not_before):
    test, names, at = data["test"], data["watches"], data["at"]
    module = _module(test)
    result = data["result"]
    changed = []
    fixtures = pin.get("fixtures", {})
    # A recording may watch additional files. It cannot turn a source into
    # a fixed input, since the worker excludes inputs from module checks.
    required = set(pin["watches"]).union(fixtures)
    checked = set(data.get("fixture_checks", ()))
    sources = set(names).difference(fixtures)
    if thread is not None and thread != data["thread"]:
        result = "thread"
    elif at < not_before:
        result = "early"
    elif (pin["test"] and test != pin["test"]) or not required.issubset(names):
        result = "wrong"
    elif not checked.issubset(fixtures) or not sources:
        result = "wrong"
    elif result not in _UNFINISHED:
        hashes = data["hashes"]
        if pin["test"] and hashes[module] != pin["test_sha256"]:
            result = "edited"
        elif any(hashes[n] != digest for n, digest in fixtures.items()):
            result = "fixture_edited"
        else:
            result = _drift(root, module, names, hashes, changed) or result
            if result == "pass":
                _separate_files(root, sources, fixtures)
                if checked != set(fixtures):
                    result = "no_fixture"
    return _report(result, test, names, at, changed)


def recheck_plan(root, note_id, pin, thread, not_before, storage):
    """Recover a specific test and files, never a command or code from a receipt."""
    with _receipt(root, note_id) as (_, data):
        if not data or data["result"] not in ("pass", "fail", "skipped", "error", "no_fixture"):
            raise ValueError("No completed test to recheck. Review the original task.")
    previous = _inspect_snapshot(root, data, pin, thread, not_before)
    if previous["state"] == "invalid" or data["at"] < not_before:
        raise ValueError("The recorded check does not match the note.")
    fixtures = pin.get("fixtures", {})
    test = data["test"]
    if data.get("fixture_checks", []) != sorted(fixtures):
        raise ValueError("The recorded input selection differs from the original note.")
    sources = sorted(set(data["watches"]).difference(fixtures))
    current = make_pin(root, test, sources, list(fixtures))
    if current["test_sha256"] != data["hashes"][_module(test)] or (
        pin["test"] and current["test_sha256"] != pin["test_sha256"]
    ):
        raise ValueError("Test file changed. Review the test before recording a new result.")
    if current["fixtures"] != fixtures or any(
        data["hashes"][n] != digest for n, digest in fixtures.items()
    ):
        raise ValueError("A pinned input changed. Restore it or review a new note.")
    location = check_definition(root, test)
    contents = {name: _digest(root, name) for name in sources}
    with _receipt(root, note_id, storage=storage) as (_, previous_local):
        pass
    with _receipt(root, note_id) as (_, latest):
        if latest != data:
            raise ValueError("The recording changed during review. No test ran.")
    # Comparing this plan twice also catches edits during the confirmation prompt.
    return Recheck(storage, current, data, contents, previous_local, location)
