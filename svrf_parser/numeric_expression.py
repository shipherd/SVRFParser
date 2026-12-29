"""Ordinary SVRF numeric expressions, not property or net-ratio formulas."""

import math
import operator
from decimal import Decimal
from typing import NamedTuple

from . import ast
from .tokens import OutOfRangeReal


def _modulus(a, b):
    r = math.fmod(a, b)
    # The reference does not specify the sign convention for a nonzero remainder.
    return None if r and (a < 0 or b < 0) else r


_UNARY = {"+": operator.pos, "-": operator.neg, "!": lambda x: x == 0, "~": lambda x: x <= 0}
_BINARY = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv,
           "^": math.pow, "%": _modulus}
FUNCTIONS = {"CEIL": (1, math.ceil), "FLOOR": (1, math.floor), "TRUNC": (1, math.trunc),
             "SQRT": (1, math.sqrt), "ABS": (1, abs), "EXP": (1, math.exp), "LOG": (1, math.log),
             "SIN": (1, math.sin), "COS": (1, math.cos), "TAN": (1, math.tan),
             "MIN": (2, min), "MAX": (2, max)}


def _literal(node):
    if isinstance(node.value, OutOfRangeReal):
        return None
    try:
        x = float(node.value)
        return x if math.isfinite(x) else None
    except (OverflowError, ValueError):
        return None


class DecimalParts(NamedTuple):
    """Unsigned coefficient times 10**power, with no trailing coefficient zeros."""
    coefficient: str | None
    power: int


def literal_parts(value, actual=None):
    """Inspect the source, never the formatted float or the result of arithmetic."""
    while isinstance(value, ast.UnaryOp) and value.op in {"+", "-"}:
        value = value.operand
    if isinstance(value, ast.LayerRef) and actual is not None:
        return literal_parts(actual.expression if isinstance(actual, ast.MacroNumericArgument) else actual)
    if not isinstance(value, ast.NumberLiteral) or _literal(value) is None:
        return None
    if isinstance(value.value, int):
        text = str(abs(value.value))
    else:
        text = value._number_text
        if not text or float(text) != abs(value.value):
            return None  # Constructed or edited AST.
    if not value.value:
        return DecimalParts("0", 0)
    end = text.find("e")
    if end < 0:
        end = text.find("E")
    exponent = 0
    if end < 0:
        end = len(text)
    else:
        i = end + 1
        negative = text[i] == "-"
        i += text[i] in "+-"
        while i < len(text):
            exponent = 10 * exponent + int(text[i])
            if exponent > len(text) + 4096:
                break
            i += 1
        if negative:
            exponent = -exponent
    point = text.find(".", 0, end)
    if point >= 0:
        exponent -= end - point - 1
    start = 0
    while text[start] in "0.+-":
        start += 1
    while text[end - 1] in "0.":
        end -= 1
        exponent += text[end] != "."
    # Very long spellings can still be checked for integrality without
    # materializing the coefficient. Keep this limit in sync with native.
    digits = end - start - (start <= point < end)
    coefficient = text[start:end].replace(".", "") if digits <= 1536 else None
    return DecimalParts(coefficient, exponent)


def literal_decimal(value):
    """Return the unsigned magnitude as written, without rounding through binary64."""
    while isinstance(value, ast.UnaryOp) and value.op in {"+", "-"}:
        value = value.operand
    if not isinstance(value, ast.NumberLiteral):
        return None
    if isinstance(value.value, int):
        return Decimal(abs(value.value))
    if not value._number_text:
        return None
    if _literal(value) is None or float(value._number_text) != abs(value.value):
        return None  # The caller edited the value after parsing.
    if not value.value:
        return Decimal(0)
    return Decimal(value._number_text)


class BoundaryNumber(float):
    """Possible sides of one for magnitudes that are indistinguishable in binary64."""

    __slots__ = ("sides",)

    def __new__(cls, value, sides=frozenset()):
        result = super().__new__(cls, value)
        result.sides = sides
        return result


class RoundedFraction(BoundaryNumber):
    """A stored variable whose fractional spelling rounded to an integer."""

    __slots__ = ()


AT_ONE = frozenset({0})
BELOW_ONE = frozenset({-1})
ABOVE_ONE = frozenset({1})


def unit_sides(value, lookup=None):
    """Classify a magnitude already known to equal one in binary64, not arithmetic."""
    while isinstance(value, ast.UnaryOp) and value.op in {"+", "-"}:
        value = value.operand
    if lookup is not None and isinstance(value, ast.LayerRef):
        return getattr(lookup(value), "sides", AT_ONE) or AT_ONE
    exact = literal_decimal(value)
    if exact is None or exact == 1:
        return AT_ONE
    return BELOW_ONE if exact < 1 else ABOVE_ONE


def integral_operand(value, lookup, *, quoted_refs=False):
    """Preserve decimal integrality through aliases and signs, not arithmetic."""
    while isinstance(value, ast.UnaryOp) and value.op in {"+", "-"}:
        value = value.operand
    if lookup is not None and (isinstance(value, ast.LayerRef) or quoted_refs and isinstance(value, ast.StringLiteral)):
        return not isinstance(lookup(value), RoundedFraction)
    return integral_literal(value)


def integral_literal(value):
    """Check spelling for literals; nonliteral fields use the normal scalar evaluator."""
    while isinstance(value, ast.UnaryOp) and value.op in {"+", "-"}:
        value = value.operand
    if not isinstance(value, ast.NumberLiteral):
        return True
    if _literal(value) is None:
        return False
    if isinstance(value.value, int):
        return True
    if not value.value.is_integer():
        return False
    exact = literal_parts(value)
    return exact is None or exact.power >= 0


def valid_layer_literal(layer):
    """Validate a physical layer ID without accepting a fraction rounded to one."""
    x = layer.value
    return 0 <= x <= 1048575 and int(x) == x and integral_literal(layer)


def constant_number(node, *, lookup=None, on_error=None, quoted_refs=False, require_finite=False):
    """Fold finite, known operands only. Check grammar only for explicitly numeric fields."""
    if isinstance(node, ast.NumberLiteral) and not require_finite:
        return _literal(node)
    work = [(node, 0)]
    values = []
    while work:
        item, arity = work.pop()
        issue = None
        result = None
        known = False
        try:
            if arity:
                site, item = item
                right = values.pop()
                left = values.pop() if arity == 2 else None
                known = right is not None and (arity == 1 or left is not None)
                if on_error and right is not None and (
                    item in (operator.truediv, _modulus) and right == 0
                    or item is math.sqrt and right < 0 or item is math.log and right <= 0
                    or item is math.pow and left is not None and
                    (left == 0 and right < 0 or left < 0 and not right.is_integer())
                ):
                    on_error("semantic.numeric.domain", "Numeric operation is undefined for these operands", site)
                    return None
                if arity == 1:
                    if right is not None:
                        result = item(right)
                        if item is math.exp and result == 0:
                            result = None
                else:
                    if left is not None and right is not None:
                        result = item(left, right)
                        if result == 0 and left and right and item in (operator.mul, operator.truediv, math.pow):
                            result = None
            elif isinstance(item, ast.NumberLiteral):
                known = True
                result = _literal(item)
            elif isinstance(item, ast.LayerRef) or (on_error is None or quoted_refs) and isinstance(item, ast.StringLiteral):
                result = lookup(item) if lookup else None
            elif isinstance(item, ast.UnaryOp) and item.op in _UNARY:
                work.extend((((item, _UNARY[item.op]), 1), (item.operand, 0)))
                continue
            elif isinstance(item, ast.BinaryOp) and item.op in _BINARY:
                work.extend((((item, _BINARY[item.op]), 2), (item.right, 0), (item.left, 0)))
                continue
            elif isinstance(item, ast.FuncCall):
                entry = FUNCTIONS.get(item.name.upper())
                if entry is None:
                    issue = ("semantic.numeric.function", "Unknown function in ordinary numeric expression")
                elif len(item.args) != entry[0]:
                    issue = ("semantic.numeric.arity", "Wrong number of arguments for numeric function")
                else:
                    work.append(((item, entry[1]), entry[0]))
                    work.extend((arg, 0) for arg in reversed(item.args))
                    continue
            else:
                issue = ("semantic.numeric.expression", "Expected an ordinary numeric expression")
            if result is not None:
                result = float(result)
                if not math.isfinite(result):
                    result = None
        except (ArithmeticError, ValueError):
            result = None
        if require_finite and known and result is None and on_error:
            on_error("semantic.directive.invalid_value", "Numeric value is outside the supported range", node)
            return None
        if issue and on_error:
            on_error(*issue, item)
            return None
        if result is None and on_error is None:
            return None
        values.append(result)
    return values.pop()
