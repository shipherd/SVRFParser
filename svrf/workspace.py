"""In-memory compilation roots with dependency tracking on actual include reads."""

from __future__ import annotations

import ctypes as c
from collections.abc import Mapping
from os import PathLike, fspath
from posixpath import normpath
from threading import RLock

from . import _ffi
from .compiler import _encode, _validate
from .document import Document, Status


def _name(filename):
    value = fspath(filename)
    if not isinstance(value, str):
        raise TypeError("Expected a text workspace path")
    if "\0" in value or ":" in value:
        raise ValueError("Expected a relative workspace path")
    if not value.isascii():
        value.encode("utf-8")  # Reject unencodable components even before normalization.
    value = normpath(value.replace("\\", "/"))
    if value.startswith(("/", "../")) or value in (".", ".."):
        raise ValueError("Expected a relative workspace path")
    return value


class Workspace:
    """Virtual source tree, with paths relative to one logical run directory.

    No includes are read from disk. A changed source invalidates all roots
    that accessed it, including indirect reads and previously missing paths.
    Workspace keys accept either separator. Use / in portable INCLUDE paths:
    the native parser resolves dot segments before invoking the reader, and
    on POSIX it does not treat backslashes as separators.
    """

    def __init__(self, sources=None, *, strict=True):
        self._lock = RLock()
        self._strict = strict
        self._sources = {}
        self._cache = {}
        self._dependencies = {}
        self._readers = {}
        for path, source in (sources or {}).items():
            self.update(path, source)

    def _affected(self, names):
        return frozenset(root for name in names for root in self._readers.get(name, ()))

    def affected_roots(self, paths) -> frozenset[str]:
        """Return validated roots that read any given path, including nested misses."""
        if isinstance(paths, (str, bytes, PathLike)):
            paths = (paths,)
        names = {_name(path) for path in paths}
        with self._lock:
            return self._affected(names)

    def apply_changes(self, mapping: Mapping) -> frozenset[str]:
        """Atomically replace text or bytes and delete paths mapped to None.

        Duplicate normalized names raise ValueError; missing deletes raise
        KeyError. Return the roots invalidated by actual content changes.
        """
        if not isinstance(mapping, Mapping):
            raise TypeError("Expected a mapping of workspace paths to sources")
        changes = {}
        for path, source in mapping.items():
            name = _name(path)
            if name in changes:
                raise ValueError("Duplicate normalized workspace path")
            changes[name] = None if source is None else _encode(source)
        return self._commit(changes)

    def _commit(self, changes):
        with self._lock:
            # Check every deletion against the same revision before publishing edits.
            changed = {}
            for name, data in changes.items():
                if data is None and name not in self._sources:
                    raise KeyError(name)
                if self._sources.get(name) != data:
                    changed[name] = data
            if not changed:
                return frozenset()
            roots = self._affected(changed)
            for name, data in changed.items():
                if data is None:
                    del self._sources[name]
                else:
                    self._sources[name] = data
            # Releasing a document can re-enter validate through a weakref callback.
            retired = [self._evict(root) for root in roots]
        del retired
        return roots

    def _evict(self, root):
        for source in self._dependencies.pop(root, ()):
            readers = self._readers[source]
            readers.remove(root)
            if not readers:
                del self._readers[source]
        return self._cache.pop(root, None)

    def update(self, path, source: str | bytes) -> frozenset[str]:
        """Replace one file. Return the roots invalidated by the edit."""
        return self._commit({_name(path): _encode(source)})

    def remove(self, path) -> frozenset[str]:
        return self._commit({_name(path): None})

    def dependencies(self, path) -> frozenset[str]:
        """Names read on the last validation, including the root and misses."""
        with self._lock:
            return self._dependencies.get(_name(path), frozenset())

    def validate(self, path, *, analyze=False) -> Document:
        """Validate a root, optionally requesting the native semantic graph."""
        root = _name(path)
        analyze = bool(analyze)
        with self._lock:
            cached = self._cache.get(root)
            if cached is not None and analyze in cached:
                return cached[analyze]
            data = self._sources[root]
            accessed = {root}
            errors = []
            # The reader's buffers must remain valid until the next call.
            borrowed = None

            @_ffi.Reader
            def read(_, filename, contents, identity):
                nonlocal borrowed
                try:
                    try:
                        name = _name(filename.bytes().decode("utf-8"))
                    except ValueError:  # Includes malformed UTF-8.
                        return Status.IO_ERROR
                    accessed.add(name)
                    value = self._sources.get(name)
                    if value is None:
                        return Status.IO_ERROR
                    key = name.encode("utf-8")
                    borrowed = c.c_char_p(value), c.c_char_p(key)
                    contents[0] = _ffi.String(c.cast(borrowed[0], _ffi.Ptr), len(value))
                    identity[0] = _ffi.String(c.cast(borrowed[1], _ffi.Ptr), len(key))
                    return Status.OK
                except BaseException as exc:
                    # ctypes callbacks must not unwind into C.
                    errors.append(exc)
                    return Status.IO_ERROR

            opts = _ffi.Validation(parser=_ffi.Options(self._strict, 0), filename=root.encode(),
                                   reader=c.cast(read, _ffi.Ptr), keep_unclassified=1)
            result = _validate(data, opts, analyze=True) if analyze else _validate(data, opts)
            if errors:
                raise errors[0]
            if self._dependencies.get(root) != accessed:
                self._evict(root)
                self._dependencies[root] = frozenset(accessed)
                for name in accessed:
                    self._readers.setdefault(name, set()).add(root)
            # Besides $ substitutions, deck PRECISION can resolve bare names
            # through getenv. The runtime doesn't report which names it read.
            sources = (self._sources.get(name, b"") for name in accessed)
            if not any(b"$" in source or b"PRECISION" in source.upper() for source in sources):
                self._cache.setdefault(root, {})[analyze] = result
            return result
