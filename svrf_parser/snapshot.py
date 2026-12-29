"""Immutable validation results and a persistent index of top-level statements."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from types import MappingProxyType

from . import ast
from .database_units import PrecisionArguments
from .diagnostics import Diagnostic
from .dialect_profile import ProgramDialectProfile
from .name_syntax import SpelledName
from .numeric_expression import BoundaryNumber
from .tokens import OutOfRangeReal
from .unresolved_policy import UnresolvedPolicySummary
from .validation_common import ValidationResult


class _List(tuple):
    """Distinguish frozen lists from tuples when rebuilding a mutable AST."""

    __slots__ = ()
    __hash__ = tuple.__hash__

    # Diagnostics compare their metadata by value, including list-valued fields.
    def __eq__(self, other):
        return tuple.__eq__(self, tuple(other) if isinstance(other, list) else other)

    def __ne__(self, other):
        return tuple.__ne__(self, tuple(other) if isinstance(other, list) else other)


@dataclass(frozen=True, slots=True)
class _Precision(Sequence):
    items: tuple
    fields: MappingProxyType

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        return self.items[i]


@dataclass(frozen=True, eq=False)
class SnapshotNode:
    """Read-only AST fields. Moved nodes share their original syntax and text."""

    __slots__ = ("_type", "_fields", "_offset", "_columns")
    _type: type
    _fields: MappingProxyType
    _offset: int
    _columns: int

    @property
    def node_type(self):
        return self._type.__name__

    @property
    def source_text(self):
        text = self._fields["_text"]
        return text.text() if isinstance(text, (ast._SourceFragment, _Source)) else text

    @property
    def span(self):
        return ((self.line, self.col), (self.end_line, self.end_col))

    def shares_syntax(self, other):
        """True even when a previous edit moved this unchanged subtree."""
        return isinstance(other, SnapshotNode) and self._fields is other._fields

    def __getattr__(self, name):
        fields = self._fields
        if name not in fields:
            raise AttributeError(name)
        value = fields[name]
        if not (self._offset or self._columns):
            return value
        if name in ("start_offset", "end_offset"):
            return value + self._offset
        if name == "col" or name == "end_col" and fields["end_line"] == fields["line"]:
            return value + self._columns
        if isinstance(value, (SnapshotNode, tuple)):
            return _shift(value, self._offset, fields["line"], self._columns)
        return value

    def iter_fields(self, include_position=False):
        for name in ast._iter_slot_names(self._type):
            if include_position or name not in ast._POSITION_FIELDS:
                yield name, getattr(self, name)

    def walk(self):
        """Yield nodes in the same order as the mutable AST."""
        stack = [self]
        while stack:
            item = stack.pop()
            if isinstance(item, SnapshotNode):
                yield item
                stack.extend(reversed([value for _, value in item.iter_fields()]))
            elif isinstance(item, (tuple, _Precision, _Statements)):
                stack.extend(reversed(item))

    def materialize(self):
        """Build a detached, editable subtree, including its private source sites."""
        return _convert(self, freeze=False)


def _shift(value, offset, line, columns):
    if not (offset or columns):
        return value
    if isinstance(value, tuple):
        return type(value)(_shift(item, offset, line, columns) for item in value)
    if not isinstance(value, (SnapshotNode, _Statements)):
        return value
    if value.line != line:
        columns = 0
    if not (offset or columns):
        return value
    return replace(value, _offset=value._offset + offset, _columns=value._columns + columns)


@dataclass(frozen=True, slots=True, eq=False)
class _Statements(Sequence):
    """Balanced, fixed-count sequence. Offsets and first-line columns shift lazily."""

    _left: _Statements | SnapshotNode
    _right: _Statements | SnapshotNode
    _size: int
    _start: int
    line: int
    _offset: int = 0
    _columns: int = 0

    @classmethod
    def build(cls, items, start, end):
        if end - start == 1:
            return items[start]
        mid = (start + end) // 2
        left = cls.build(items, start, mid)
        right = cls.build(items, mid, end)
        return cls(left, right, end - start, left.start_offset, left.line)

    @property
    def start_offset(self):
        return self._start + self._offset

    def _child(self, child):
        return _shift(child, self._offset, self.line, self._columns)

    def __len__(self):
        return self._size

    def __getitem__(self, i):
        if isinstance(i, slice):
            return tuple(self[j] for j in range(*i.indices(self._size)))
        if i < 0:
            i += self._size
        if not 0 <= i < self._size:
            raise IndexError(i)
        mid = self._size // 2
        child = self._child(self._left if i < mid else self._right)
        return child[i if i < mid else i - mid] if isinstance(child, _Statements) else child

    def _leaves(self, reverse=False, positioned=True):
        stack = [self]
        while stack:
            block = stack.pop()
            if isinstance(block, _Statements):
                a, b = (block._right, block._left) if reverse else (block._left, block._right)
                stack.append(block._child(b) if positioned else b)
                stack.append(block._child(a) if positioned else a)
            else:
                yield block

    def __iter__(self):
        return self._leaves()

    def __reversed__(self):
        return self._leaves(reverse=True)

    def locate(self, offset):
        index, block = 0, self
        while isinstance(block, _Statements):
            if offset >= block._right.start_offset + block._offset:
                index += block._size // 2
                block = block._child(block._right)
            else:
                block = block._child(block._left)
        return index, block

    def edited(self, index, node, line, delta):
        left, right = self._child(self._left), self._child(self._right)
        mid = self._size // 2
        if index < mid:
            left = left.edited(index, node, line, delta) if mid > 1 else node
            right = _shift(right, delta, line, delta)
        else:
            right = right.edited(index - mid, node, line, delta) if self._size - mid > 1 else node
        return _Statements(left, right, self._size, left.start_offset, left.line)


@dataclass(frozen=True, slots=True, eq=False)
class _Source:
    """Rule-local edits leave all inter-statement text untouched."""

    statements: _Statements
    gaps: tuple[str, ...]

    def text(self):
        parts = []
        for gap, node in zip(self.gaps, self.statements._leaves(positioned=False)):
            parts.extend((gap, node.source_text))
        parts.append(self.gaps[-1])
        return "".join(parts)


@lru_cache(maxsize=None)
def _slots(cls):
    return tuple(slot for base in reversed(cls.__mro__) for slot in vars(base).get("__slots__", ()))


@lru_cache(maxsize=None)
def _locked(cls):
    # Some strings/numbers carry spelling or precision in writable slots.
    def reject(self, *args):
        raise AttributeError("read-only snapshot value")

    return type(cls.__name__, (cls,), {"__slots__": (), "__setattr__": reject, "__delattr__": reject})


def _convert(root, *, freeze, detach=False):
    """Copy between ASTs and snapshots iteratively, preserving shared source sites."""
    pending, memo = [], {}

    def copy(value):
        if type(value) in (str, int, float, bool, type(None)):
            return value
        if isinstance(value, (ast.AstNode, SnapshotNode)):
            if value not in memo:
                if freeze:
                    fields = {}
                    memo[value] = SnapshotNode(type(value), MappingProxyType(fields), 0, 0)
                    pending.append((value, fields))
                else:
                    memo[value] = object.__new__(value._type)
                    pending.append((value, memo[value]))
            return memo[value]
        if isinstance(value, (PrecisionArguments, _Precision)):
            if freeze:
                return _Precision(tuple(map(copy, value)), copy(value._fields))
            result = PrecisionArguments()
            result.extend(map(copy, value))
            result._fields = copy(value.fields)
            return result
        if isinstance(value, (list, _List, _Statements)):
            return (_List if freeze else list)(map(copy, value))
        if isinstance(value, tuple):
            return tuple(map(copy, value))
        if isinstance(value, (dict, MappingProxyType)):
            data = {copy(key): copy(item) for key, item in value.items()}
            return MappingProxyType(data) if freeze else data
        if isinstance(value, ast._SourceFragment) and detach:
            return value.text()
        if isinstance(value, _Source):
            return value.text()
        if isinstance(value, (ast._SourceFragment, SpelledName, OutOfRangeReal, BoundaryNumber)):
            key = id(value)
            if key not in memo:
                cls = _locked(type(value)) if freeze else type(value).__base__
                if isinstance(value, str):
                    result = str.__new__(cls, value)
                elif isinstance(value, float):
                    result = float.__new__(cls, value)
                else:
                    result = object.__new__(cls)
                for slot in _slots(cls):
                    object.__setattr__(result, slot, getattr(value, slot))
                memo[key] = result
            return memo[key]
        return value

    result = copy(root)
    while pending:
        source, target = pending.pop()
        if freeze:
            for name in _slots(type(source)):
                target[name] = copy(getattr(source, name))
        else:
            for name in source._fields:
                setattr(target, name, copy(getattr(source, name)))
    return result


def _diagnostic(item, freeze):
    if item.metadata is None:
        return item
    return replace(item, metadata=_convert(item.metadata, freeze=freeze))


def _profile(profile, freeze):
    if profile is None:
        return None
    return replace(profile, feature_counts=_convert(profile.feature_counts, freeze=freeze),
                   dialect_counts=_convert(profile.dialect_counts, freeze=freeze))


def _references(previous, diagnostics, rule, line, delta):
    """Splice rule-local unresolved references and move only affected locations."""
    before, after = [], []
    for item in previous:
        if item.start_offset < rule.start_offset:
            before.append(item)
        elif item.start_offset >= rule.end_offset - delta:
            if delta:
                item = replace(item, start_offset=item.start_offset + delta, end_offset=item.end_offset + delta,
                               col=item.col + (delta if item.line == line else 0),
                               end_col=item.end_col + (delta if item.end_line == line else 0))
            after.append(item)
    return (*before, *(_diagnostic(item, True) for item in diagnostics), *after)


@dataclass(frozen=True, slots=True, eq=False)
class ValidationSnapshot:
    """Immutable validation of one source version, independent of the session."""

    _text: str | _Source
    valid: bool
    program: SnapshotNode | None
    errors: tuple[Diagnostic, ...]
    warnings: tuple[Diagnostic, ...]
    profile: ProgramDialectProfile | None
    policy_summary: UnresolvedPolicySummary
    _gaps: tuple[str, ...] = ()

    @property
    def text(self):
        return self._text.text() if isinstance(self._text, _Source) else self._text

    def __bool__(self):
        return self.valid

    @property
    def diagnostics(self):
        return self.errors + self.warnings

    @classmethod
    def _from_result(cls, text, result, indexed):
        program = _convert(result.program, freeze=True, detach=indexed)
        gaps = []
        if indexed:
            items = program.statements
            end = 0
            for item in items:
                gaps.append(text[end:item.start_offset])
                end = item.end_offset
            gaps.append(text[end:])
            statements = _Statements.build(items, 0, len(items))
            program = replace(program, _fields=MappingProxyType(dict(program._fields, statements=statements)))
        return cls(text, result.valid, program, tuple(_diagnostic(d, True) for d in result.errors),
                   tuple(_diagnostic(d, True) for d in result.warnings), _profile(result.profile, True),
                   result.policy_summary, tuple(gaps))

    def _edited(self, index, rule, line, delta, text, diagnostics):
        node = _convert(rule, freeze=True, detach=True)
        statements = self.program.statements.edited(index, node, line, delta)
        if text is None:
            text = _Source(statements, self._gaps)
        end_col = self.program.end_col + (delta if self.program.end_line == line else 0)
        fields = dict(self.program._fields, statements=statements, _text=text,
                      end_offset=self.program.end_offset + delta, end_col=end_col)
        program = replace(self.program, _fields=MappingProxyType(fields))
        if not (self.errors or self.warnings or diagnostics):
            return replace(self, _text=text, program=program)
        refs = _references(self.diagnostics, diagnostics, rule, line, delta)
        errors = tuple(d for d in refs if d.is_error)
        warnings = tuple(d for d in refs if not d.is_error)
        summary = replace(self.policy_summary, raw_unresolved_count=len(refs),
                          deduped_unresolved_count=len(refs), remaining_unresolved_count=len(refs))
        return replace(self, _text=text, program=program, valid=not errors, errors=errors, warnings=warnings,
                       policy_summary=summary)

    def materialize(self) -> ValidationResult:
        """Return a fresh mutable result without parsing or validating again."""
        return ValidationResult(
            self.valid, [_diagnostic(d, False) for d in self.errors],
            [_diagnostic(d, False) for d in self.warnings],
            self.program.materialize() if self.program is not None else None,
            _profile(self.profile, False), self.policy_summary,
        )
