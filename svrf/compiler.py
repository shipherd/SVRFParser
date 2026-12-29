"""SVRF compiler frontend. The native C17 library owns parsing and validation."""

from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
import ctypes as c
from itertools import islice
import os
from pathlib import Path
import stat
from threading import RLock

from . import _ffi
from .document import Document, _document


def _encode(source):
    if isinstance(source, str):
        return str.encode(source, "utf-8")
    if type(source) is bytes:
        return source
    if isinstance(source, bytes):
        # Native buffer lengths must not come from an overridable __len__.
        return memoryview(source).tobytes()
    raise TypeError("Expected SVRF text or bytes")


def _filename(path):
    if path is None:
        return None
    value = _encode(os.fspath(path))
    if b"\0" in value:
        raise ValueError("NUL in path")
    return value


def parse(source: str | bytes, *, strict=True) -> Document:
    """Parse without accessing the filesystem. Inspect status and diagnostics."""
    data = _encode(source)
    lib = _ffi.library()
    output = _ffi.Ptr()
    options = _ffi.Options(strict, 0)
    status = lib.svrf_parse(data, len(data), c.byref(options), c.byref(output))
    return _document(lib, output.value, status, False)


def parse_file(path, *, strict=True) -> Document:
    """Read exactly one file, regardless of its extension."""
    return parse(Path(path).read_bytes(), strict=strict)


def validate(source: str | bytes, *, strict=True, filename=None, follow_includes=False,
             run_directory=None, practical=False, analyze=False) -> Document:
    """Validate an isolated source, optionally enabling textual includes explicitly."""
    name = _filename(filename)
    directory = _filename(run_directory)
    if follow_includes and not directory and (not name or name.startswith(b"<") and name.endswith(b">")):
        raise ValueError("Supply filename or run_directory to resolve includes")
    options = _ffi.Validation(
        parser=_ffi.Options(strict, 0), filename=name,
        skip_includes=not follow_includes, run_directory=directory or None,
        practical=practical, keep_unclassified=1,
    )
    return _validate(_encode(source), options, analyze=analyze)


def _validate(data, options, *, analyze=False):
    lib = _ffi.library()
    output = _ffi.Ptr()
    validate_buffer = lib.svrf_analyze if analyze else lib.svrf_validate
    status = validate_buffer(data, len(data), c.byref(options), c.byref(output))
    return _document(lib, output.value, status, True)


def validate_file(path, **options) -> Document:
    """Read a file and validate it. Relative includes use the run directory."""
    name = os.fsdecode(path)
    return validate(Path(name).read_bytes(), filename=name, **options)


def _files(path):
    if not isinstance(path, (str, bytes, os.PathLike)):
        for item in path:
            yield Path(os.fsdecode(item))
        return

    # Path ordering compares components, so sorted depth-first traversal is global.
    stack = [Path(os.fsdecode(path))]
    while stack:
        current = stack.pop()
        info = current.lstat()
        if stat.S_ISDIR(info.st_mode):
            if os.name == "nt" and info.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT:
                continue
            stack.extend(sorted(current.iterdir(), reverse=True))
        elif stat.S_ISREG(info.st_mode) or (
            stat.S_ISLNK(info.st_mode) and stat.S_ISREG(current.stat().st_mode)
        ):
            yield current


def validate_files(paths, *, workers=1, **options):
    """Yield (path, document) in input order, with at most workers tasks in flight.

    Directories are traversed in sorted order without following directory links.
    A sequence of paths is streamed in caller order. All regular files are
    candidates, including hidden and extensionless files. Traversal and read
    errors propagate after any earlier results.
    """
    if not isinstance(workers, int) or workers < 1:
        raise ValueError("workers must be a positive integer")
    files = _files(paths)
    if workers == 1:
        for path in files:
            yield path, validate_file(path, **options)
        return
    _ffi.library()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = deque()
        error = None
        while True:
            if error is None:
                try:
                    for path in islice(files, workers - len(pending)):
                        pending.append((path, pool.submit(validate_file, path, **options)))
                except Exception as exc:
                    # A prefetch failure belongs after every already submitted file.
                    error = exc
            if not pending:
                break
            path, future = pending.popleft()
            yield path, future.result()
            del future
        if error is not None:
            raise error


class Session:
    """Validate consecutive versions of one isolated source, without disk access."""

    def __init__(self, *, strict=True):
        self._options = _ffi.Options(strict, 0)
        self._current = None
        self._lock = RLock()

    def clear(self):
        """Drop the session's reference. Previously returned documents stay valid."""
        with self._lock:
            self._current = None

    def snapshot(self, source: str | bytes) -> Document:
        """Reuse proven-independent rules, otherwise perform full validation."""
        data = _encode(source)
        output, reused = _ffi.Ptr(), _ffi.Size()
        lib = _ffi.library()
        with self._lock:
            # Keep the owner alive through the native call even on re-entry.
            previous = self._current
            status = lib.svrf_validate_incremental(
                previous._ptr if previous is not None else None, data, len(data),
                c.byref(self._options), c.byref(output), c.byref(reused))
            self._current = _document(lib, output.value, status, True,
                                      reused=reused.value, lock=self._lock)
            return self._current

    def apply_edit(self, start: int, end: int, replacement: str) -> Document:
        """Replace a half-open range of decoded character offsets, not bytes."""
        if not isinstance(replacement, str):
            raise TypeError("replacement must be a string")
        with self._lock:
            if self._current is None:
                raise ValueError("Create a snapshot before applying edits")
            text = self._current.raw.decode("utf-8")
            if not 0 <= start <= end <= len(text):
                raise ValueError("Invalid edit range")
            return self.snapshot(text[:start] + replacement + text[end:])
