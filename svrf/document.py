"""Read-only views of an owned native result. No AST crosses the ABI eagerly."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import ctypes as c
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, localcontext
from enum import IntEnum
from operator import index
from threading import RLock
from weakref import finalize, ref

from . import _ffi


class Status(IntEnum):
    OK = 0
    LEX_ERROR = 1
    PARSE_ERROR = 2
    IO_ERROR = 3
    NO_MEMORY = 4
    LIMIT = 5
    BAD_ARGUMENT = 6


@dataclass(frozen=True, slots=True)
class Position:
    byte: int
    offset: int
    line: int
    column: int


@dataclass(frozen=True, slots=True)
class Span:
    begin: Position
    end: Position


@dataclass(frozen=True, slots=True)
class Origin:
    span: Span
    filename: str = field(repr=False)
    include_stack: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    severity: str
    message: str = field(repr=False)
    span: Span
    origin: Origin
    symbol: str = field(repr=False)
    reference_context: str | None
    occurrences: int


def _span(raw):
    return Span(*(Position(p.byte, p.offset, p.line, p.column) for p in (raw.begin, raw.end)))


def _origin(raw):
    return Origin(_span(raw.span), raw.filename.text(),
                  tuple(raw.include_stack[i].text() for i in range(raw.include_depth)))


def _diagnostic(raw):
    return Diagnostic(raw.code.decode(), "error" if raw.severity else "warning",
                      raw.message.text(), _span(raw.span), _origin(raw.origin),
                      raw.symbol.text(), raw.reference_context.decode() if raw.reference_context else None,
                      raw.occurrences)


def _value(doc, ptr):
    lib = doc._lib
    kind = lib.svrf_typeof(ptr)
    if kind == 0:
        return None
    if kind == 1:
        return bool(lib.svrf_boolean(ptr))
    if kind == 2:
        spelling = lib.svrf_text(ptr).text()
        try:
            with localcontext():
                number = Decimal(spelling)
        except InvalidOperation:
            return spelling
        return number if number.is_finite() else spelling
    if kind == 3:
        return lib.svrf_text(ptr).text()
    if kind == 4:
        return _array(doc, ptr, lib.svrf_count(ptr))
    if kind == 5:
        return _node(doc, ptr)
    raise RuntimeError("Unexpected native value type")


class _View:
    __slots__ = ()

    def __new__(cls, *args, **kwargs):
        raise TypeError(f"{cls.__name__} objects are created by the SVRF frontend")

    def __init__(self):
        raise TypeError("Native SVRF views cannot be reinitialized")

    def __setattr__(self, name, value):
        raise AttributeError(f"{type(self).__name__} is read-only")

    def __delattr__(self, name):
        raise AttributeError(f"{type(self).__name__} is read-only")

    def __reduce__(self):
        raise TypeError("Native SVRF views cannot be pickled")

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


def _node(doc, ptr):
    """Borrow a non-null native node from its owning document."""
    doc._require_live()
    if not ptr:
        raise ValueError("Missing SVRF node")
    node = object.__new__(Node)
    object.__setattr__(node, "_doc", doc)
    object.__setattr__(node, "_ptr", ptr)
    return node


class Node(_View, Mapping):
    """A lazy mapping of typed fields. Keeping a node keeps its document alive."""

    __slots__ = ("_doc", "_ptr")

    def __eq__(self, other):
        if not isinstance(other, Node):
            return NotImplemented
        return self._doc is other._doc and self._ptr == other._ptr

    def __hash__(self):
        return hash((self._doc, self._ptr))

    @property
    def kind(self) -> str:
        return self._doc._lib.svrf_node_kind(self._ptr).decode()

    @property
    def span(self) -> Span:
        return _span(self._doc._lib.svrf_value_span(self._ptr))

    @property
    def origin(self) -> Origin:
        lib = self._doc._lib
        return _origin(lib.svrf_locate(self._doc._ptr, lib.svrf_value_span(self._ptr)))

    @property
    def source(self) -> str:
        lib = self._doc._lib
        return lib.svrf_source(self._doc._ptr, lib.svrf_value_span(self._ptr)).text()

    def __len__(self):
        return self._doc._lib.svrf_count(self._ptr)

    def __iter__(self):
        for i in range(len(self)):
            yield self._doc._lib.svrf_field_name(self._ptr, i).decode()

    def __getitem__(self, name):
        for i, key in enumerate(self):
            if name == key:
                return _value(self._doc, self._doc._lib.svrf_at(self._ptr, i))
        raise KeyError(name)


def _array(doc, ptr, size, nodes=None):
    view = object.__new__(_Array)
    object.__setattr__(view, "_doc", doc)
    object.__setattr__(view, "_ptr", ptr)
    object.__setattr__(view, "_size", size)
    object.__setattr__(view, "_nodes", nodes)
    return view


class _Array(_View, Sequence):
    __slots__ = ("_doc", "_ptr", "_size", "_nodes")

    def __len__(self):
        return self._size

    def __getitem__(self, key):
        if isinstance(key, slice):
            return tuple(self[i] for i in range(*key.indices(self._size)))
        i = index(key)
        if i < 0:
            i += self._size
        if not 0 <= i < self._size:
            raise IndexError(key)
        if self._nodes is not None:
            self._doc._require_live()
            return _node(self._doc, self._nodes.items[i])
        return _value(self._doc, self._doc._lib.svrf_at(self._ptr, i))


def _release(lib, ptr, lookup, lock):
    # Related incremental snapshots may share arenas on non-atomic C hosts.
    with lock:
        lib.svrf_index_free(lookup)
        lib.svrf_free(ptr)


def _document(lib, ptr, status, validated, *, reused=0, lock=None):
    """Take ownership of exactly one result returned by the native frontend."""
    doc = object.__new__(Document)
    lookup = _ffi.Ptr()
    lock = lock if lock is not None else RLock()
    release = finalize(doc, _release, lib, ptr, lookup, lock)
    # A shutdown callback may still be reading a live document.
    release.atexit = False
    try:
        status = Status(status)
        if status == Status.NO_MEMORY:
            raise MemoryError("SVRF allocation failed")
        if status == Status.BAD_ARGUMENT or not ptr:
            raise ValueError("Invalid SVRF call")
        object.__setattr__(doc, "_library", lib)
        object.__setattr__(doc, "_address", ptr)
        object.__setattr__(doc, "_index", lookup)
        object.__setattr__(doc, "_lock", lock)
        object.__setattr__(doc, "_release", release)
        object.__setattr__(doc, "_status", status)
        object.__setattr__(doc, "_validated", validated)
        object.__setattr__(doc, "_reused", reused)
        object.__setattr__(doc, "_semantics", None)
    except BaseException:
        release()
        raise
    return doc


class Document(_View):
    """Immutable result. A successful parse alone is not semantic validation."""

    __slots__ = ("_library", "_address", "_index", "_lock", "_release", "_status",
                 "_validated", "_reused", "_semantics", "__weakref__")

    def _require_live(self):
        # Cyclic GC can run weakref callbacks before a __del__ rescues a view.
        if not self._release.alive:
            raise ReferenceError("The SVRF document has been released")

    @property
    def _lib(self):
        self._require_live()
        return self._library

    @property
    def _ptr(self):
        self._require_live()
        return self._address

    @property
    def status(self) -> Status:
        return self._status

    @property
    def valid(self) -> bool | None:
        if not self._validated:
            return None
        return self.status == Status.OK and bool(self._lib.svrf_valid(self._ptr))

    @property
    def root(self) -> Node | None:
        return _value(self, self._lib.svrf_root(self._ptr))

    @property
    def semantics(self):
        """The shared semantic model for an analyzed document."""
        with self._lock:
            self._require_live()
            model = self._semantics() if self._semantics is not None else None
            if model is None:
                from .semantics import SemanticModel
                model = SemanticModel(self)
                # Model nodes retain this document, so only cache a weak reference.
                object.__setattr__(self, "_semantics", ref(model))
            return model

    @property
    def text(self) -> str:
        return self._lib.svrf_input(self._ptr).text()

    @property
    def raw(self) -> bytes:
        """Lossless, unexpanded source, even if the input was not UTF-8."""
        return self._lib.svrf_input(self._ptr).bytes()

    def split_keywords(self) -> tuple[Span, ...]:
        """Audit physical line breaks inside supported negated spatial heads."""
        audit = self._lib.svrf_split_keywords
        spans = (_ffi.Span * 8)()
        count = audit(self._ptr, spans, len(spans))
        if count == _ffi.Size(-1).value:
            raise RuntimeError("Unable to inspect keyword boundaries")
        if count > len(spans):
            spans = (_ffi.Span * count)()
            if audit(self._ptr, spans, count) != count:
                raise RuntimeError("Unable to collect keyword boundaries")
        return tuple(_span(spans[i]) for i in range(count))

    @property
    def reused_rules(self) -> int:
        return self._reused

    @property
    def diagnostic_count(self) -> int:
        return self._lib.svrf_diagnostic_count(self._ptr)

    @property
    def diagnostics(self) -> tuple[Diagnostic, ...]:
        """Errors followed by warnings, stable within each severity."""
        return tuple(sorted(self.emitted, key=lambda item: item.severity != "error"))

    @property
    def emitted(self) -> tuple[Diagnostic, ...]:
        """Diagnostics in the original C API and CLI emission order."""
        return tuple(_diagnostic(self._lib.svrf_diagnostic_at(self._ptr, i).contents)
                     for i in range(self.diagnostic_count))

    def nodes(self, kind: str) -> Sequence[Node]:
        """Return a preorder slice. The first query builds one shared index."""
        if "\0" in kind:
            raise KeyError(kind)
        with self._lock:
            if not self._index:
                if self._lib.svrf_index_create(self._ptr, c.byref(self._index)):
                    raise MemoryError("Unable to build the SVRF syntax index")
        nodes = _ffi.Nodes()
        if not self._lib.svrf_index_get(self._index, kind.encode(), c.byref(nodes)):
            raise KeyError(kind)
        return _array(self, None, nodes.size, nodes)

    @property
    def rules(self) -> Sequence[Node]:
        return self.nodes("RuleCheckBlock")
