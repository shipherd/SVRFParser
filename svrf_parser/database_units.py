"""Deck precision after preprocessing, independent of layout-grid RESOLUTION."""

import os
import re
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from math import isfinite, ulp

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end
from .modifiers import QuotedScalar
from .numeric_expression import BoundaryNumber, RoundedFraction, integral_literal, literal_parts
from .preprocessor_guards import compatible, configuration_rows, coverage
from .scalar_values import scoped_lookup, variable_value
from .semantic_symbols import ValidationScope
from .tokens import TokenType as T


class PrecisionArguments(list):
    """Keep the public scalar arguments and their original numeric fields together."""

    __slots__ = ("_fields",)

    def __init__(self):
        super().__init__()
        self._fields = {}

    def field(self, i):
        field = self._fields.get(i)
        return field if field is not None and field.value is self[i] else self[i]

    def read_number(self, p, start, sites):
        if start != p.pos and len(self) >= 2:
            return False
        i, group, sign = start, None, None
        depth = 0
        number = False
        while True:
            token = p.tokens[i]
            if (i > p.pos and p.tokens[i-1].type == T.NEWLINE and (token.raw == "(" or i > start)
                    and p._segmenter.starts_infix_line(i)):
                break
            if token.raw == "(":
                if group is None:
                    group = i
                depth += 1
            elif sign is None and token.raw in {"+", "-"}:
                sign = token.raw
            else:
                number = token.type == T.NUMBER and not p._field_definition(i)
                break
            i = p._next_non_newline_index(i+1)

        if group is None and (not number or p._compact_field_end(i) != i+1):
            return False
        end = i+1 if number else i
        while depth:
            j = p._next_non_newline_index(end)
            if p.tokens[j].raw != ")":
                break
            depth -= 1
            end = j+1
        if depth or not number:
            # Stop a broken group before the next directive, even after a split sign.
            close = atom_end(p, group)
            if close is not None and not number and self and group == start and start != p.pos:
                return False
            stop = close or end
            t = p.tokens[group]
            raise ParseError("Expected a grouped precision number", t.line, t.col, t,
                             recovery_end=stop, recovery_limit=stop)

        value = -token.value if sign == "-" else token.value
        p.pos = end
        field = p._finish_node(ast.NumberLiteral(value), start)
        field._number_text = token.raw
        self._fields[len(self)] = field
        self.append(value)
        sites.append(p._finish_node(ast.LayerRef(value), start))
        return True


def precision_name(value):
    if isinstance(value, QuotedScalar):
        return str(value)
    if type(value) is not str:
        return ""
    if not value.startswith("$"):
        return value if re.fullmatch(r"[A-Za-z0-9_.]+", value) else ""
    name = value[2:-1] if value.startswith("${") and value.endswith("}") else value.removeprefix("$")
    return name if name.isascii() and name.isidentifier() else ""


def _precision_value(field, known, lookup, *, environment, integer):
    """Positive value, None for a declared but unresolved variable, zero for invalid input."""
    value = field.value if isinstance(field, ast.NumberLiteral) else field
    name = precision_name(value)
    if name:
        # The rule precision is deck-wide, not a prior VARIABLE declaration.
        if not environment and value.isascii() and value.upper() in {"$PRECISION", "$PRECISION_N", "$PRECISION_D"}:
            return None
        if known(name.upper()):
            value = lookup(ast.LayerRef(name))
            if value is None:
                return None
            if isinstance(value, BoundaryNumber):
                if integer and isinstance(value, RoundedFraction):
                    return 0
                value = float(value)
        elif environment and type(value) is str and name.isidentifier():
            value = os.environ.get(name, "").strip()
            if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?", value):
                return 0
            field = ast.NumberLiteral(float(value))
            field._number_text = value.lstrip("+-")
            value = field.value
    if type(value) not in (int, float):
        return 0
    try:
        value = float(value)
    except OverflowError:
        return 0
    if not isfinite(value) or value <= 0 or integer and (not value.is_integer() or not integral_literal(field)):
        return 0
    return value


def precision_scale(args, known, lookup, *, environment):
    if len(args) not in (1, 2):
        return 0
    fields = (args.field(i) for i in range(len(args))) if isinstance(args, PrecisionArguments) else args
    values = [_precision_value(x, known, lookup, environment=environment, integer=len(args) == 2)
              for x in fields]
    if 0 in values:
        return 0
    if None in values:
        return None
    scale = values[0] if len(args) == 1 else values[1] / values[0]
    return scale if isfinite(scale) else 0


@dataclass(frozen=True, slots=True)
class _Scale:
    value: float
    ratio: Fraction | None
    short_numerator: bool = field(default=False, compare=False)

    def __hash__(self):
        return hash(self.ratio if self.ratio is not None else self.value)

    def __eq__(self, other):
        if not isinstance(other, _Scale):
            return NotImplemented
        # Division of individually rounded fields can split equal ratios.
        if self.ratio is None and other.ratio is None:
            return self.value == other.value
        return self.ratio == other.ratio


_DEFAULT = _Scale(1000.0, Fraction(1000), True)


def _source_scale(args, value):
    if not isinstance(args, PrecisionArguments):
        return _Scale(value, None)
    values = []
    for i in range(len(args)):
        parts = literal_parts(args.field(i))
        if parts is None or parts.coefficient is None:
            return _Scale(value, None)
        # Decimal parses these bounded digits independently of the process's
        # integer-string limit and the active decimal arithmetic context.
        values.append(Fraction(Decimal(parts.coefficient + "e" + str(parts.power))))
    # The single field or the second field is the numerator.
    short = len(parts.coefficient) + max(0, parts.power) <= 309
    return _Scale(value, values[0] if len(values) == 1 else values[1] / values[0], short)


class DatabaseUnits:
    """Use a scale only if every reachable configuration at the field agrees."""

    def __init__(self, statements, guards):
        self._possible, self._certain = {}, {}
        self._unknown, self._invalid = set(), set()
        root = guards.root
        # PRECISION applies deck-wide even when the operation precedes it.
        # Only prior variables may supply its numerator and denominator.
        facts, scope = {}, ValidationScope()
        for n, r, certain in configuration_rows(statements, guards):
            if isinstance(n, (ast.Include, ast.EncryptedBlock, ast.TvfScript)):
                self._unknown.add(r)
            elif isinstance(n, ast.VariableDef):
                value = None
                if certain and not n.environment and len(n.values) == 1 and not isinstance(n.values[0], ast.StringLiteral):
                    prior = scoped_lookup(facts, scope, guards, query=r)
                    value = variable_value(n.values[0], prior)
                facts.setdefault((n.name.upper(), ()), []).append((r, value))
            elif isinstance(n, ast.Directive) and n.keywords == ["PRECISION"]:
                lookup = scoped_lookup(facts, scope, guards, query=r)
                x = precision_scale(n.arguments, lambda name: (name, ()) in facts, lookup, environment=True)
                if x is None:
                    self._unknown.add(r)
                elif x == 0:
                    self._invalid.add(r)
                else:
                    scale = _source_scale(n.arguments, x)
                    self._possible.setdefault(scale, set()).add(r)
                    if certain:
                        self._certain.setdefault(scale, set()).add(r)
        self._uniform = self._resolve(root)
        self._cache = {root: self._uniform}

    def _resolve(self, query):
        if any(compatible(r, query) for r in self._unknown):
            return None
        scales = [x for x, rows in self._possible.items() if any(compatible(r, query) for r in rows)]
        # A bad setting blocks the implicit default, not a fully covered valid scale.
        default = not any(compatible(r, query) for r in self._invalid)
        if not scales:
            return _DEFAULT if default else None
        if len(scales) == 1:
            scale = scales[0]
            same_default = scale.ratio == 1000 if scale.ratio is not None else scale.value == 1000
            if default and same_default or coverage(self._certain.get(scale, ()), query) == 2:
                return scale
        return None

    def at(self, region):
        if region is None:
            return None
        if self._uniform is not None:
            return self._uniform
        if region not in self._cache:
            self._cache[region] = self._resolve(region)
        return self._cache[region]


def off_database_grid(value, scale, expr, actual=None):
    if scale is None:
        return False
    if scale.ratio is not None and (parts := literal_parts(expr, actual)) is not None:
        if parts.coefficient == "0":
            return False
        if scale.ratio == 1000:
            return parts.power < -3
        if parts.coefficient is not None:
            distance = Fraction(Decimal(parts.coefficient + "e" + str(parts.power)))
            return (distance * scale.ratio).denominator != 1
        # A normalized coefficient lacks a 2 or a 5. Even before division,
        # a numerator below 10**309 < 2**1027 cannot supply 1027 of either.
        if parts.power <= -1027 and scale.short_numerator:
            return True
    # Computed operands retain the evaluator's binary64 rounding allowance.
    if not isfinite(dbu := value * scale.value):
        return False
    if dbu == 0:
        return value != 0
    near = round(dbu)
    return dbu != near and (not near or abs(dbu-near) > min(1e-8, 2*ulp(dbu)))
