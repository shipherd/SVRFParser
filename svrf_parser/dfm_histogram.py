"""Fields of a DFM HISTOGRAM report; no data or output file is opened."""

from . import ast
from .measurement_fields import argument, head, no_extra_field, phrase
from .numeric_expression import integral_operand
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

OP = "DFM HISTOGRAM"
_CELL_FLAGS = {"NOPSEUDO", "NOEMPTY", "ACCUMULATE"}
_BINNING = {"BIN", "BINS", "STEP", "AVERAGE"}
_HEADS = {"PROPERTY", "MIN", "MAX", "BY", "COMMENT"} | _BINNING | _CELL_FLAGS


def _literal(p, label, *, path=False):
    i = p._next_non_newline_index()
    value = None if head(p, i, _HEADS) else p._literal_field(path=path)
    if value is None:
        p._field_error(f"{OP} requires {label}", i)
    return p._finish_node(ast.StringLiteral(str(value)), i)


def parse_histogram(p, loc):
    operands = [_literal(p, "an output filename", path=True)]
    while True:
        i = p._next_non_newline_index()
        token = p.tokens[i]
        if (token.type not in {T.IDENT, T.STRING, T.NUMBER} or head(p, i, _HEADS)
                or p._field_definition(i) or i != p.pos and token.type == T.IDENT
                and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)):
            break
        p.pos = i
        name = p._parse_name()
        quoted = token.type == T.STRING and p.pos == i+1
        value = ast.StringLiteral(name) if quoted else ast.LayerRef(name)
        operands.append(p._finish_node(value, i))
    if len(operands) == 1:
        p._field_error(f"{OP} requires an input layer", i)
    if not p._take_field_token(T.IDENT, "PROPERTY"):
        p._field_error(f"{OP} requires PROPERTY", i)
    prop = _literal(p, "a property name")
    options = [p._finish_node(ast.GeometryOption("PROPERTY", [prop]), i)]
    seen = {"PROPERTY"}
    while True:
        i = p._next_non_newline_index()
        if not head(p, i, _HEADS):
            break
        key = p.tokens[i].value
        group = "binning" if key in _BINNING else key
        if key in _CELL_FLAGS:
            p._field_error(f"{key} requires BY CELL", i)
        if group in seen and key != "COMMENT":
            p._field_error(f"Repeated or conflicting {OP} option: {key}", i)
        seen.add(group)
        p.pos = i+1
        args = []
        if key == "BY":
            phrase(p, ("CELL",), "BY")
            key = "BY CELL"
            flags = set()
            while head(p, j := p._next_non_newline_index(), _CELL_FLAGS):
                flag = p.tokens[j].value
                if flag in flags:
                    p._field_error(f"Repeated BY CELL option: {flag}", j)
                flags.add(flag)
                p.pos = j+1
                args.append(p._finish_node(ast.GeometryOption(flag, []), j))
        elif key == "COMMENT":
            args.append(_literal(p, "a comment"))
        elif key in {"MIN", "MAX"} and head(p, j := p._next_non_newline_index(), {"AUTO"}):
            p.pos = j+1
            key += " AUTO"
        else:
            args.append(argument(p, _HEADS, f"{OP} {key}", "a numeric value", numeric=True))
            if key == "BIN":
                key = "BINS"
        options.append(p._finish_node(ast.GeometryOption(key, args), i))
    no_extra_field(p, OP)
    return ast.DRCOp(OP, operands, [], options, **loc)


def validate_histogram(v, node, scope):
    for opt in node.modifiers:
        if isinstance(opt, ast.GeometryOption) and opt.kind == "BINS" and opt.arguments:
            count = opt.arguments[0]
            lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
            value = constant_number(count, lookup=lookup)
            if value is not None and (not value.is_integer() or not integral_operand(count, lookup)):
                v.error("semantic.histogram.bin_count", "The histogram bin count must be an integer", count)
