"""Immutable, document-local bindings and dependency queries over the native validator."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from operator import itemgetter
from string import ascii_lowercase, ascii_uppercase

from .document import Document, Node, Origin, Span, _node, _origin, _span


_UPPER = str.maketrans(ascii_lowercase, ascii_uppercase)


@dataclass(frozen=True, slots=True)
class Symbol:
    """One declaration, not one spelling. Guard alternatives have separate indices."""

    index: int
    name: str
    kind: str
    declaration: Node
    scope: Node | None
    conditional: bool


@dataclass(frozen=True, slots=True)
class Reference:
    """A use and all possible targets before external-symbol policy filtering."""

    name: str
    role: str
    status: str
    site: Node | None
    owner: Node | None
    targets: tuple[Symbol, ...]
    conditional: bool
    _scalar_span: Span | None = field(repr=False)
    _scalar_origin: Origin | None = field(repr=False)

    @property
    def span(self) -> Span:
        return self.site.span if self.site is not None else self._scalar_span

    @property
    def origin(self) -> Origin:
        return self.site.origin if self.site is not None else self._scalar_origin


def _reference(doc, row, symbols):
    # Some fields (e.g. named members of an original layer) are positioned
    # scalar values, not nodes. Never treat an atom as a native node.
    site = span = origin = None
    if doc._lib.svrf_typeof(row.site) == 5:
        site = _node(doc, row.site)
    else:
        raw = doc._lib.svrf_value_span(row.site)
        span = _span(raw)
        origin = _origin(doc._lib.svrf_locate(doc._ptr, raw))
    return Reference(row.name.text(), row.role.decode(), row.status.decode(), site,
                     _node(doc, row.owner) if row.owner else None,
                     tuple(symbols[row.targets[j]] for j in range(row.target_count)),
                     bool(row.conditional), span, origin)


def _positions(references, physical):
    """Prefix maxima let backwards searches stop before unrelated intervals."""
    groups = defaultdict(list)
    for ref in references:
        if physical:
            origin = ref.origin
            name, span = origin.filename, origin.span
        else:
            name, span = None, ref.span
        groups[name].append((span.begin.offset, span.end.offset, ref))
    for entries in groups.values():
        entries.sort(key=itemgetter(0))
        furthest = 0
        for i, (start, end, ref) in enumerate(entries):
            furthest = max(furthest, end)
            entries[i] = (start, end, ref, furthest)
    return dict(groups)


class SemanticModel:
    """Read-only symbol graph. Results remain valid after workspace edits."""

    __slots__ = ("_symbols", "_references", "_names", "_uses", "_forward", "_reverse",
                 "_positions", "__weakref__")

    def __init__(self, document: Document):
        ptr = document._lib.svrf_semantics(document._ptr)
        if not ptr:
            raise ValueError("Semantic analysis unavailable; validate with analyze=True and a parseable source")
        rows = ptr.contents
        symbols = []
        names = defaultdict(list)
        owners = {}
        for i in range(rows.symbol_count):
            row = rows.symbols[i]
            symbol = Symbol(i, row.name.text(), row.kind.decode(), _node(document, row.declaration),
                            _node(document, row.scope) if row.scope else None, bool(row.conditional))
            symbols.append(symbol)
            names[symbol.name].append(symbol)
            # A formal parameter shares the declaration node of its macro.
            if symbol.kind != "parameter":
                owners[symbol.declaration] = symbol

        refs = []
        uses = defaultdict(list)
        forward = defaultdict(dict)
        reverse = defaultdict(dict)
        for i in range(rows.reference_count):
            ref = _reference(document, rows.references[i], symbols)
            refs.append(ref)
            origin = owners.get(ref.owner)
            for target in ref.targets:
                uses[target.index].append(ref)
                if origin is not None:
                    forward[origin.index][target.index] = target
                    reverse[target.index][origin.index] = origin
        self._symbols = tuple(symbols)
        self._references = tuple(refs)
        self._names = {name: tuple(group) for name, group in names.items()}
        self._uses = {i: tuple(group) for i, group in uses.items()}
        self._forward = {i: tuple(group.values()) for i, group in forward.items()}
        self._reverse = {i: tuple(group.values()) for i, group in reverse.items()}
        self._positions = {}

    @property
    def symbols(self) -> tuple[Symbol, ...]:
        return self._symbols

    @property
    def references(self) -> tuple[Reference, ...]:
        return self._references

    def find(self, name: str, kind: str | None = None) -> tuple[Symbol, ...]:
        found = self._names.get(name.translate(_UPPER), ())
        return found if kind is None else tuple(s for s in found if s.kind == kind)

    def _index(self, symbol):
        if not isinstance(symbol, Symbol) or not 0 <= symbol.index < len(self._symbols) or (
                self._symbols[symbol.index] != symbol):
            raise ValueError("Expected a symbol from this document")
        return symbol.index

    def uses(self, symbol: Symbol) -> tuple[Reference, ...]:
        return self._uses.get(self._index(symbol), ())

    def dependencies(self, symbol: Symbol) -> tuple[Symbol, ...]:
        return self._forward.get(self._index(symbol), ())

    def dependents(self, symbol: Symbol) -> tuple[Symbol, ...]:
        return self._reverse.get(self._index(symbol), ())

    def affected_rules(self, symbol: Symbol) -> tuple[Symbol, ...]:
        """Conservative reverse closure of indexed edges, including guarded alternatives."""
        pending = [self._index(symbol)]
        seen = set()
        rules = []
        while pending:
            i = pending.pop()
            if i in seen:
                continue
            seen.add(i)
            if self._symbols[i].kind == "rule":
                rules.append(self._symbols[i])
            pending.extend(s.index for s in self._reverse.get(i, ()))
        return tuple(sorted(rules, key=lambda s: s.index))

    def definitions_at(self, offset: int, *, filename: str | None = None) -> tuple[Symbol, ...]:
        """Find the innermost use by aggregate or file-local character offset."""
        if offset < 0:
            raise ValueError("A character offset cannot be negative")
        physical = filename is not None
        index = self._positions.get(physical)
        if index is None:
            index = self._positions.setdefault(physical, _positions(self._references, physical))
        entries = index.get(filename, ())
        i = bisect_right(entries, offset, key=itemgetter(0))
        matches = {}
        width = None
        while i:
            i -= 1
            start, end, ref, furthest = entries[i]
            if furthest <= offset:
                break
            if end <= offset:
                continue
            # An actual operand is more specific than its enclosing macro call.
            if width is None or end - start < width:
                matches.clear()
                width = end - start
            if end - start == width:
                for target in ref.targets:
                    matches[target.index] = target
        return tuple(matches[i] for i in sorted(matches))

    def expand(self, *, max_depth=64, max_calls=10000):
        """Trace symbolic macro invocations without evaluating Tcl or rewriting source."""
        from .expansion import expand
        return expand(self, max_depth=max_depth, max_calls=max_calls)
