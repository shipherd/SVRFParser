"""DFM FILL result selection, stack output definitions and compression."""

from math import isclose, isfinite

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, head, keep_infix_line, no_extra_field, scalar_end
from .numeric_expression import constant_number, integral_literal, integral_operand, literal_decimal
from .offgrid import selection_layer_kind
from .preprocessor_guards import coverage
from .scalar_values import scoped_lookup
from .tokens import TokenType as T

OP = "DFM FILL"
_ORDER = ("COLOR", "HLAYER", "VERSION", "COMPRESS", "TEXTTAG", "ENVELOPE", "BLOCKOUT")
_WORDS = frozenset(_ORDER)
_CODE = "semantic.dfm_fill."
_MIN_GEOMETRY = {"RECTFILL": 4, "POLYFILL": 6, "STRETCHFILL": 7, "STRIPE": 1}


def _name(p, label=None, *, variable=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if keep_infix_line(p, i, OP, label):
        return None
    if variable and t.type == T.NUMBER and not p._field_definition(i):
        p._field_error("COMPRESS requires a quoted prefix or string variable", i)
    if (t.type not in {T.IDENT, T.STRING, T.NUMBER} or p._field_definition(i) or head(p, i, _WORDS)
            or (not label or i != p.pos) and t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and (p._field_starts_statement(i) or t.value in p._segmenter.config.infix_words)):
        if label:
            p._field_error(OP + " requires " + label, i)
        return None
    p.pos = i
    if t.type == T.STRING:
        p.pos += 1
        value = ast.StringLiteral(t.value)
    elif variable:
        value = ast.LayerRef(p._parse_name())
    else:
        value = ast.TraceName(p._parse_name(preserve_case=True))
    return p._finish_node(value, i)


def _guard_version(p):
    # An incomplete sign must not turn the next directive into a scalar name.
    start = i = p._next_non_newline_index()
    while p.tokens[i].raw in {"+", "-"}:
        i = p._next_non_newline_index(i + 1)
    if i != start and head(p, i, _WORDS):
        p._field_error("VERSION requires a numeric value", i)
    if not p._field_definition(i):
        if p.tokens[i].type != T.IDENT or p.tokens[i+1].raw in {":", "::"} or not p._field_starts_statement(i):
            return
        # A command word such as PRECISION may also start a scalar expression.
        end = scalar_end(p, i, lambda parser, j: head(parser, j, _WORDS))
        if end is not None and head(p, p._next_non_newline_index(end), _WORDS):
            return
    t = p.tokens[start]
    raise ParseError("VERSION requires a numeric value", t.line, t.col, t, recovery_end=i, recovery_limit=i)


def parse(p, loc):
    names = [_name(p, "a fill specification")]
    while (item := _name(p)) is not None:
        names.append(item)
    fields = []
    last = -1
    while head(p, i := p._next_non_newline_index(), _WORDS):
        kind = p.tokens[i].value
        if _ORDER.index(kind) <= last:
            p._field_error("Repeated or misplaced DFM FILL " + kind, i)
        last = _ORDER.index(kind)
        p.pos = i + 1
        args = []
        if kind in {"COLOR", "TEXTTAG"}:
            args.append(_name(p, "a mask name" if kind == "COLOR" else "tag text"))
        elif kind == "COMPRESS":
            prefix = _name(p, variable=True)
            if prefix is not None:
                args.append(prefix)
        elif kind == "BLOCKOUT":
            args.append(argument(p, _WORDS, kind, "a polygon layer", layer=True, keep_next=True))
        elif kind == "ENVELOPE" and head(p, j := p._next_non_newline_index(), {"EXACT", "BOUNDARY"}):
            kind += " " + p.tokens[j].value
            p.pos = j + 1
        elif kind in {"VERSION", "ENVELOPE"}:
            if kind == "VERSION":
                _guard_version(p)
            args.append(argument(p, _WORDS, kind, "a numeric value", numeric=True, keep_next=True))
        fields.append(p._finish_node(ast.GeometryOption(kind, args), i))
    no_extra_field(p, OP)
    return ast.DRCOp(OP, names, [], fields, **loc)


def fact_fields(op):
    for f in op.modifiers:
        if f.kind in {"BLOCKOUT", "VERSION", "ENVELOPE"}:
            yield ("layer" if f.kind == "BLOCKOUT" else "scalar"), f.arguments[0]


def _text(x):
    return x.value if isinstance(x, ast.StringLiteral) else x.name


def record(v, spec, scope):
    path = v.symbol_table.guards.resolve(scope.branch_path)
    if path is None:
        return
    key = (spec.name.upper(), scope.lexical_owners)
    if spec.variant == "SHAPE":
        stripe = any(isinstance(c, ast.DfmClause) and c.keywords == ["STRIPE"] for c in spec.body)
        v.fill_shapes.setdefault(key, []).append((path, stripe))
    else:
        _check_windows(v, spec, scope)
        outputs = _outputs(v, spec, scope, path)
        v.fill_specs.setdefault(key, []).append((path, outputs))


def _flag(item, word):
    return isinstance(item, ast.LayerRef) and item.name == word


def _dimensions(v, clause, lookup):
    args = clause.arguments
    count = next((i for i, x in enumerate(args) if _flag(x, "BACKUP") or _flag(x, "WRAP")), len(args))
    if count not in (1, 2):
        v.error("semantic.directive.argument_shape", "Expected one or two dimensions", args[2] if count else clause)
        return None
    dims = []
    for arg in args[:count]:
        number = constant_number(arg, lookup=lookup)
        if number is not None and number <= 0:
            v.error(_CODE + "dimension", "Expected a positive window dimension", arg)
            number = None
        dims.append((arg, number))
    return dims if count == 2 else dims * 2


def _check_windows(v, spec, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for i, clause in enumerate(spec.body):
        if not isinstance(clause, ast.DfmClause) or clause.keywords not in (["WINDOW"], ["GWINDOW"]):
            continue
        window = _dimensions(v, clause, lookup)
        # STEP is also a fill primitive option. Only consume an adjacent window step.
        step = spec.body[i+1] if i+1 < len(spec.body) else None
        if not isinstance(step, ast.DfmClause) or step.keywords != ["STEP"]:
            continue
        offsets = _dimensions(v, step, lookup)
        if not window or not offsets:
            continue
        for (_, size), (site, pitch) in zip(window, offsets):
            if size is None or pitch is None:
                continue
            ratio = size / pitch
            if size < pitch or (clause.keywords == ["WINDOW"] and
                                (not isfinite(ratio) or not isclose(ratio, round(ratio), rel_tol=1e-15))):
                v.error(_CODE + "step", "STEP is incompatible with the window dimension", site)
                break


def _dynamic_name(item, params):
    return "$" in _text(item) or isinstance(item, ast.LayerRef) and item.name in params


def _has_geometry(head, args, start=0):
    # A bare primitive or cell name can be a placeholder for a continuation.
    if head == "FILLSHAPE":
        return start > 0 and len(args) > start
    if not start and args and isinstance(args[0], ast.StringLiteral):
        start = 1
    return head in _MIN_GEOMETRY and len(args) - start >= _MIN_GEOMETRY[head]


def _check_group(v, group, count, bounded):
    if group.keywords[0] == "FILLSTACK":
        if not 1 <= count <= 56:
            v.error(_CODE + "stack_count", "FILLSTACK requires 1 to 56 OUTPUT groups", group)
        elif not bounded:
            v.error(_CODE + "stack_unbounded", "FILLSTACK needs a bounded output", group)
    elif count and not bounded:
        v.error(_CODE + "unbounded", "A fill pattern needs a bounded output", group)


def _stack_number(v, field, numbers):
    literal = field
    while isinstance(literal, ast.UnaryOp) and literal.op in {"+", "-"}:
        literal = literal.operand
    if not isinstance(literal, ast.NumberLiteral):
        return False
    value = constant_number(field)
    if value is None or value <= 0 or not value.is_integer() or not integral_literal(field):
        v.error(_CODE + "stack_number", "Expected a positive integer output number", field)
        return True
    # Different output IDs may round to the same binary64 value.
    number = literal_decimal(literal)
    if number is None:
        number = abs(literal.value)
    if number in numbers:
        v.error(_CODE + "stack_number", "Repeated output number in FILLSTACK", field)
    numbers.add(number)
    return True


def _outputs(v, spec, scope, path):
    # Keep coordinate fields, shape references and stack output names distinct.
    names = set()
    group = None
    has_stack = False
    closed = True
    params = scope.macro_owner.params if scope.macro_owner else ()
    for clause in spec.body:
        if not isinstance(clause, ast.DfmClause) or not clause.keywords:
            closed = False
            group = None
            continue
        head = clause.keywords[0]
        args = clause.arguments
        if head in {"FILLSTACK", "FILLSHAPE", "RECTFILL", "POLYFILL", "STRETCHFILL", "STRIPE"}:
            if group:
                _check_group(v, group, count, bounded)
                if not count and not bounded:
                    closed = False
            group = clause
            stack = head == "FILLSTACK"
            count, bounded = 0, _has_geometry(head, args)
            if stack:
                has_stack = True
                numbers = set()
            continue
        if head != "OUTPUT":
            continue
        if group is None:
            closed = False
            continue
        i = 0
        if args and (_stack_number(v, args[0], numbers) if stack else isinstance(args[0], ast.NumberLiteral)):
            i += 1
        elif stack and group.arguments:
            v.error(_CODE + "stack_number", "A named FILLSTACK requires numbered outputs", clause)
        if stack and i < len(args) and _flag(args[i], "VIA"):
            i += 1
        if i < len(args) and _flag(args[i], "UNBOUNDED"):
            i += 1
        else:
            bounded = True
        count += 1
        if not stack and not _has_geometry(group.keywords[0], args, i+1):
            closed = False
            group = None
            continue
        if stack and (i == len(args) or (len(args) - i) % 2):
            v.error(_CODE + "stack_pair", "Expected output and shape pairs in FILLSTACK", clause)
            closed = False
            continue
        if stack:
            for shape in args[i+1::2]:
                if isinstance(shape, ast.LayerRef) and _dynamic_name(shape, params):
                    continue
                if not isinstance(shape, ast.StringLiteral):
                    v.error(_CODE + "stack_pair", "Expected a quoted fill shape name", shape)
                    continue
                name = shape.value.upper()
                if "$" not in name and name not in params:
                    v.stack_shapes.append((name, scope.lexical_owners, path, shape))
        fields = args[i::2] if stack else args[i:i+1]
        for label in fields:
            if not isinstance(label, (ast.LayerRef, ast.StringLiteral)) or _dynamic_name(label, params):
                closed = False
                if not stack:
                    group = None
            else:
                names.add(_text(label).upper())
    if group:
        _check_group(v, group, count, bounded)
    # None means unknown; a complete unnamed pattern has a known empty set.
    return (names if closed and group and (count or bounded) else None), has_stack


def _visible(table, name, owners):
    return [item for depth in range(len(owners) + 1)
            for item in table.get((name, owners[:depth]), ())]


def finish(v):
    for name, owners, path, site in v.stack_shapes:
        matches = _visible(v.fill_shapes, name, owners)
        level = coverage({r for r, _ in matches}, path)
        if level < 2:
            if level:
                v.warning(_CODE + "conditional_shape", "The fill shape is not available on every path", site)
            else:
                v.warning(_CODE + "unknown_shape", "No matching DFM SPEC FILL SHAPE", site)
        elif coverage({r for r, stripe in matches if stripe}, path) == 2:
            v.error(_CODE + "stack_stripe", "FILLSTACK cannot use a STRIPE shape", site)
    for name, owners, path, op, params in v.fill_uses:
        matches = _visible(v.fill_specs, name, owners)
        level = coverage({r for r, _ in matches}, path)
        if level != 2:
            if level:
                v.warning(_CODE + "conditional_spec", "The fill specification is not available on every path", op.operands[0])
            else:
                v.warning(_CODE + "unknown_spec", "No matching DFM SPEC FILL", op.operands[0])
        elif len(matches) == 1:
            outputs, stack = matches[0][1]
            if stack:
                for field in op.modifiers:
                    if field.kind in {"TEXTTAG", "BLOCKOUT"}:
                        v.error(_CODE + "stack_option", field.kind + " excludes FILLSTACK", field)
            if outputs is None:
                continue
            for out in op.operands[1:]:
                key = _text(out).upper()
                if key not in outputs and key not in params and "$" not in key:
                    v.error(_CODE + "output", "No such output in the fill specification", out)


def validate(v, op, scope):
    path = v.symbol_table.guards.resolve(scope.branch_path)
    name = _text(op.operands[0]).upper()
    params = scope.macro_owner.params if scope.macro_owner else ()
    if path is not None and "$" not in name and name not in params:
        v.fill_uses.append((name, scope.lexical_owners, path, op, params))
    fields = {m.kind: m for m in op.modifiers}
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    count = len(op.operands) - 1
    for label in op.operands:
        if not _text(label):
            v.error(_CODE + "name", "Expected a nonempty fill name", label)
    for f in op.modifiers:
        k = f.kind
        if k in {"HLAYER", "VERSION", "TEXTTAG"} and "COMPRESS" not in fields:
            v.error(_CODE + "compress", k + " requires COMPRESS", f)
        if k in {"HLAYER", "TEXTTAG"} and count:
            v.error(_CODE + "outputs", k + " excludes output names", f)
        if k.startswith("ENVELOPE") and "COMPRESS" in fields:
            v.error(_CODE + "envelope", "ENVELOPE excludes COMPRESS", f)
        if k in {"VERSION", "ENVELOPE"}:
            x = f.arguments[0]
            value = constant_number(x, lookup=lookup, on_error=v.error, require_finite=k == "VERSION")
            if k == "VERSION" and value is not None and (
                    value <= 0 or not value.is_integer() or not integral_operand(x, lookup)):
                v.error(_CODE + "version", "VERSION requires a positive integer", x)
        if k == "BLOCKOUT":
            if count != 1 or "COLOR" in fields:
                v.error(_CODE + "blockout", "BLOCKOUT requires one output and excludes COLOR", f)
            layer = f.arguments[0]
            if selection_layer_kind(v, scope, layer) in {"edge", "error"}:
                v.error(_CODE + "layer_kind", "BLOCKOUT requires a polygon layer", layer)
