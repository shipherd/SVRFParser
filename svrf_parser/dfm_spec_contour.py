"""Contour specifications with polygon or property inputs and named outputs."""

import math
import sys

from . import ast, measurement_fields as mf, via_redundancy
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .name_syntax import SpelledName, ascii_name_key, layer_operand_key
from .offgrid import layer_type
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T


HEADS = {("DFM", "SPEC", "CONTOUR")}
_KEYS = {"PROPERTY", "OUTPUT", "GRADIENT", "INSIDE", "PIX", "APERTURE", "HALO", "AUTO"}
_COMPARISONS = PARSER_SPEC.table("comparison_symbols")
_CODE = "semantic.dfm_contour."


def _infix(p, i):
    if not (p._segmenter.starts_infix_line(i) if p.tokens[i].raw == "(" else mf.next_field_infix(p, i)):
        return False
    # A field value before INSIDE OF is not the left operand of an INSIDE operation.
    end = mf.atom_end(p, i)
    return not (end is not None and mf.head(p, end, {"INSIDE"})
                and mf.head(p, p._next_non_newline_index(end + 1), {"OF"}))


def _key(p, i):
    if mf.head(p, i, _KEYS) and not _infix(p, i):
        key = p.tokens[i].value
        if key != "INSIDE" or not mf.head(p, p._next_non_newline_index(i + 1), {"CELL", "EDGE"}):
            return key
    return None


def _boundary(p, i):
    t = p.tokens[i]
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or _infix(p, i)):
        return True
    if (t.type != T.IDENT or p.tokens[i+1].raw in {":", "::"} or _key(p, i)
            or not p._field_starts_statement(i)):
        return False
    # A mere command prefix can be a layer immediately before an option.
    return (match_tokens(p.tokens, i) is not None or p._segmenter.starts_operation_at(i)
            or not mf.head(p, p._next_non_newline_index(i + 1), _KEYS))


def _issue(p, i, message):
    # OUTPUT can start a new row even when an earlier contour field is broken.
    end = i
    while not _boundary(p, end):
        if _key(p, end) == "INSIDE":
            j = p._next_non_newline_index(end + 1)
            if mf.head(p, j, {"OF"}):
                end = j
                j = p._next_non_newline_index(end + 1)
                if mf.head(p, j, {"LAYER"}):
                    end = j
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _quoted(p, label):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type != T.STRING or not t.value or _boundary(p, i):
        _issue(p, i, "Expected a quoted " + label + " name")
    p.pos = i + 1
    return p._finish_node(ast.StringLiteral(t.value), i)


def _layer(p):
    i = p._next_non_newline_index()
    if (_boundary(p, i) or _key(p, i) or p.tokens[i].type == T.STRING and not p.tokens[i].value):
        _issue(p, i, "Expected a contour layer")
    p.pos = i
    return _spelled(mf.argument(p, _KEYS, "DFM SPEC CONTOUR", "a layer", layer=True))


def _spelled(value):
    for ref in value.walk():
        if isinstance(ref, ast.LayerRef) and ref.source_text and ref.name != ref.source_text:
            ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or _key(p, i) or _boundary(p, i)


def _number(p, owner):
    i = p._next_non_newline_index()
    end = mf.scalar_end(p, i, _reserved)
    if end is None:
        _issue(p, i, owner + " requires a numeric value")
    for j in range(i + 1, end):
        if p.tokens[j-1].raw not in {":", "::"} and mf.head(p, j, _KEYS):
            _issue(p, j, owner + " requires a numeric value")
    p.pos = i
    return _spelled(mf.argument(p, _KEYS, owner, "a numeric value", numeric=True))


def _output(p, start, prop):
    p.pos = start + 1
    args = [_quoted(p, "output")]
    i = p._next_non_newline_index()
    while p.tokens[i].raw in _COMPARISONS:
        op = p.tokens[i].raw
        if len(args) > 1 and (len(args) > 2 or {args[1].op[0], op[0]} != {"<", ">"}):
            _issue(p, i, "Expected one lower and one upper bound")
        p.pos = i + 1
        args.append(p._finish_node(ast.Constraint(op, _number(p, "OUTPUT")), i))
        i = p._next_non_newline_index()
    if len(args) == 1:
        _issue(p, i, "OUTPUT requires a constraint")
    if not prop and _key(p, i) == "GRADIENT":
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption("GRADIENT", []), i))
    return p._finish_node(ast.GeometryOption("OUTPUT", args), start)


def _option(p, i, key):
    p.pos = i + 1
    phrase = ("OF", "LAYER") if key == "INSIDE" else ("RES",) if key == "PIX" else ()
    for word in phrase:
        j = p._next_non_newline_index()
        if not mf.head(p, j, {word}):
            _issue(p, j, key + " requires " + word)
        p.pos = j + 1
    if key == "INSIDE":
        key, value = "INSIDE OF LAYER", _layer(p)
    else:
        if key == "PIX":
            key = "PIX RES"
        j = p._next_non_newline_index()
        if key != "HALO" and _key(p, j) == "AUTO":
            p.pos = j + 1
            value = p._finish_node(ast.GeometryOption("AUTO", []), j)
        else:
            value = _number(p, key)
    return p._finish_node(ast.GeometryOption(key, [value]), i)


def parse(p, words, end):
    start = p._cur()
    if p._field_definition(end - 1):
        # The native command matcher already stops before a wrapped qualified definition.
        if p.tokens[end - 2].type == T.NEWLINE:
            return p._parse_expression(0)
        p.pos = end - 1
        _issue(p, p.pos, "Expected a contour specification, not a definition")
    p.pos = end
    args = [_quoted(p, "specification")]
    i = p._next_non_newline_index()
    prop = _key(p, i) == "PROPERTY"
    if prop:
        p.pos = i + 1
        values = [_layer(p), _quoted(p, "property")]
        args.append(p._finish_node(ast.GeometryOption("PROPERTY", values), i))
    else:
        args.append(_layer(p))
        while not _key(p, i := p._next_non_newline_index()) and not _boundary(p, i):
            args.append(_layer(p))
    i = p._next_non_newline_index()
    if _key(p, i) != "OUTPUT":
        _issue(p, i, "DFM SPEC CONTOUR requires OUTPUT")
    while _key(p, i) == "OUTPUT":
        args.append(_output(p, i, prop))
        i = p._next_non_newline_index()
    if not prop:
        for key in ("INSIDE", "PIX", "APERTURE", "HALO"):
            if _key(p, i) == key:
                args.append(_option(p, i, key))
                i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field in DFM SPEC CONTOUR")
    return ast.Directive(words, args, **p._loc(start))


def parse_operation(p, loc, op_name):
    try:
        args = []
        for label in ("specification", "output"):
            i = p._next_non_newline_index()
            mf.keep_infix_line(p, i, op_name, "a " + label + " name")
            t = p.tokens[i]
            if t.type == T.STRING and t.value and not p._field_definition(i):
                p.pos = i + 1
                arg = ast.StringLiteral(t.value)
            elif (label == "output" and t.type == T.IDENT and not p._field_definition(i)
                  and (i == p.pos or p.tokens[i + 1].raw in {":", "::"} or not p._field_starts_statement(i))):
                p.pos = i
                arg = ast.TraceName(p._parse_name(preserve_case=True))
            else:
                p._field_error(op_name + (" requires a quoted specification name" if not args
                                          else " requires an output name"), i)
            args.append(p._finish_node(arg, i))
        mf.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, args, [], [], **loc)
    except ParseError as error:
        mf.recover_field_row(p, error)
        raise


def fields(node):
    yield "literal", node.arguments[0]
    for arg in node.arguments[1:]:
        if not isinstance(arg, ast.GeometryOption):
            yield "layer", arg
        elif arg.kind in {"PROPERTY", "INSIDE OF LAYER"}:
            yield "layer", arg.arguments[0]
            if arg.kind == "PROPERTY":
                yield "literal", arg.arguments[1]
        elif arg.kind == "OUTPUT":
            yield "literal", arg.arguments[0]
            for value in arg.arguments[1:]:
                if isinstance(value, ast.Constraint):
                    yield "scalar", value.value
        elif not isinstance(arg.arguments[0], ast.GeometryOption):
            yield "scalar", arg.arguments[0]


def validate(v, node, scope):
    via_redundancy.record_contour(v, node, scope)
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for role, value in fields(node):
        if role != "literal":
            v._validate_value(value, scope, context=role)
        if role == "layer" and layer_type(v, scope, value) in {"edge", "error", "invalid"}:
            v.error(_CODE + "polygon", "Expected a polygon layer", value)

    step, half = 1.0, 10.0
    site = None
    outputs = set()
    for arg in node.arguments[1:]:
        if not isinstance(arg, ast.GeometryOption):
            continue
        key, value = arg.kind, arg.arguments[0]
        if key == "OUTPUT":
            name = ascii_name_key(value.value)
            if name in outputs:
                v.error(_CODE + "output", "Repeated contour output name", value)
            outputs.add(name)
            bounds = [x for x in arg.arguments[1:] if isinstance(x, ast.Constraint)]
            numbers = [constant_number(b.value, lookup=lookup, on_error=v.error) for b in bounds]
            if len(bounds) == 2 and None not in numbers:
                # Strict-looking angle brackets are inclusive for this operation.
                lo, hi = numbers if bounds[0].op.startswith(">") else reversed(numbers)
                if lo > hi:
                    v.error(_CODE + "interval", "Empty contour interval", bounds[1])
        elif key in {"PIX RES", "APERTURE", "HALO"} and not isinstance(value, ast.GeometryOption):
            x = constant_number(value, lookup=lookup, on_error=v.error)
            if key == "HALO":
                if x is not None and x < 0:
                    v.error(_CODE + "halo", "HALO must be nonnegative", value)
                continue
            if x is not None and not 0 < x <= 1000000:
                v.error(_CODE + "range", key + " must be positive and at most 1000000", value)
                x = None
            site = value
            if key == "PIX RES":
                step = x
            else:
                half = x
    if site is not None and step is not None and half is not None:
        ratio = (2 * half) / step
        if math.isfinite(ratio) and (ratio < 0.5 or abs(ratio - round(ratio)) > 8 * sys.float_info.epsilon * ratio):
            v.error(_CODE + "grid", "APERTURE diameter must be a multiple of PIX RES", site)


def _producer_ok(op):
    if not isinstance(op, ast.DRCOp) or op.op not in {"DFM ANALYZE", "DFM DENSITY"}:
        return False
    analyze = op.op == "DFM ANALYZE"
    centers = not analyze
    bounds = op.constraints
    step = window = ()
    for field in op.modifiers:
        if isinstance(field, ast.AnalyzeFormula):
            bounds = field.constraints
        elif getattr(field, "kind", None) == "CENTERS":
            centers = True
        elif getattr(field, "kind", None) == "STEP":
            step = field.arguments if analyze else field.values
        elif getattr(field, "kind", None) == "WINDOW":
            window = field.arguments if analyze else field.values
    dims = step or window
    if len(dims) == 2:
        x, y = map(constant_number, dims)
        if x is not None and y is not None and x != y:
            return False
    return centers and (analyze and not bounds or len(bounds) == 1 and bounds[0].op == ">="
                        and constant_number(bounds[0].value) in {0, None})


def _property_input(node):
    if isinstance(node, ast.Directive) and tuple(node.keywords) in HEADS:
        field = node.arguments[1]
        if isinstance(field, ast.GeometryOption) and field.kind == "PROPERTY":
            return field.arguments


def finish(v, statements):
    guards = v.symbol_table.guards
    # Avoid indexing every layer in the deck for a handful of property inputs.
    inputs = {layer_operand_key(pair[0]) for n, _, certain in configuration_rows(statements, guards)
              if certain and (pair := _property_input(n))}
    if not inputs:
        return
    invalid, known = {}, {}
    for node, region, certain in configuration_rows(statements, guards):
        if not certain:
            continue
        if isinstance(node, (ast.LayerDef, ast.LayerAssignment)):
            key = False, ascii_name_key(node.name)
            if key not in inputs:
                continue
            expr = getattr(node, "expression", None)
            if isinstance(expr, (ast.LayerRef, ast.StringLiteral)):
                continue
            table = known if _producer_ok(expr) else invalid
            table.setdefault(key, set()).add(region)
        elif pair := _property_input(node):
            layer, label = pair
            key = layer_operand_key(layer)
            if isinstance(layer, ast.NumberLiteral) or coverage(invalid.get(key, ()), region) == 2:
                v.error(_CODE + "source", "Expected a uniform DFM ANALYZE or DFM DENSITY property grid", layer)
            elif coverage(known.get(key, ()), region) == 2 and label.value != "DV":
                v.error(_CODE + "property", "Expected the DV property of the contour input", label)
