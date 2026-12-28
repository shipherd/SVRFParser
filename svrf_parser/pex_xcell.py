"""PEX XCELL selectors, device seed layers and layout imports."""

from . import ast
from .directive_scalars import boundary as scalar_boundary
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName, name_from_span, spelled_name
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


PRECEDENCE = ("PEX", "XCELL", "PRECEDENCE")
HEADS = {("PEX", "XCELL"), PRECEDENCE}
_MODES = {"CONTEXT", "PCDEF", "PRIMITIVE", "IDEAL", "NOBLOCK"}
_PCDEF = {"INTRINSIC", "IDEAL", "CONLY", "DEVICELAYER"}
_IMPORT = {"FILL", "MARKER"}
_PATHS = {"CONTEXT", "GDS", "MAP"}
_KEYS = _MODES | _PCDEF | _IMPORT | _PATHS | {"LIST", "BUSDELIM", "DX", "DY"}
_INVALID = "semantic.directive.invalid_value"


def _end(p, i):
    end = i + 1
    while p.tokens[end].raw in {":", "::"} and p.tokens[end+1].type in NAME_PART_TYPES:
        if (p.tokens[end-1].end_offset == p.tokens[end].offset
                and p.tokens[end].end_offset != p.tokens[end+1].offset):
            break
        end += 2
    return end


def _boundary(p, i):
    t = p.tokens[i]
    # A rejected bracket field or dangling qualifier still belongs to XCELL.
    if t.raw == "[" or (t.type in NAME_PART_TYPES and p.tokens[i+1].raw in {":", "::"}
                        and p.tokens[_end(p, i)].raw in {":", "::"}):
        return False
    if scalar_boundary(p, i, field=True):
        return True
    op = atom_end(p, i)
    if op is None or p.tokens[op].type != T.IDENT:
        return False
    arg = p._next_non_newline_index(op+1)
    if head(p, op, {"SIZE"}):
        return head(p, arg, {"BY"})
    if head(p, op, {"ANGLE", "AND"}) and p.tokens[arg].raw in p._segmenter.config.comparison_symbols:
        return True
    # A prefix on the right is not itself an operand. Count inputs after
    # the full head of a negated operation, not after NOT.
    if not (head(p, op, p._segmenter.config.infix_words)
            and head(p, arg, p._segmenter.config.expression_prefix_words)):
        return False
    kind, _, end = p._segmenter.expression_head(op)
    if kind != "negative":
        return kind is None
    right = atom_end(p, p._next_non_newline_index(end))
    return right is not None and (not p._segmenter.can_start_expression_token(p.tokens[right])
                                  or p._field_definition(right) or p._field_starts_statement(right))


def _recovery_end(p, end):
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].raw == "(":
            # Do not recover at a definition inside a rejected field.
            close = atom_end(p, end)
            if close is not None:
                end = close - 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _end(p, end) - 1
        end = p._next_non_newline_index(end + 1)
    return end


def _issue(p, i, message):
    end = _recovery_end(p, i)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name(p, i, *, layer=False, pattern=False):
    t = p.tokens[i]
    if (t.type not in NAME_PART_TYPES or layer and t.type == T.NUMBER
            or head(p, i, _KEYS) or _boundary(p, i)):
        _issue(p, i, "Expected a device layer" if layer else "Expected a cell name")
    end = i + 2 if pattern else _end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified name")
    for j in range(i, end, 2):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated name")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        value = ast.StringLiteral(t.value)
    elif layer:
        value = ast.LayerRef(spelled_name(p.tokens, i, end, name_from_span(p.tokens, i, end)))
    else:
        value = ast.TraceName("".join(part.raw for part in p.tokens[i:end]))
    return p._finish_node(value, i)


def _path(p, i, key):
    t = p.tokens[i]
    # A keyword can also be the first component of a compact hierarchy path.
    if (t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._compact_field_end(i, path=True) > i + 1
            or not head(p, i, _KEYS) and not _boundary(p, i)):
        value = p._literal_field(path=True)
        if value is not None and (t.type != T.STRING or closed_string(t.raw)):
            field = ast.StringLiteral(t.value) if t.type == T.STRING else ast.TraceName(value)
            return p._finish_node(field, i)
    _issue(p, i, "Expected a path after " + key)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i)


def _translation(p, i, key):
    end = scalar_end(p, i, _reserved)
    # Check wrapped arithmetic before the expression parser claims the next row.
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
    if end is None:
        _issue(p, i, "Expected a numeric translation")
    quoted = False
    for j in range(i + 1, end):
        if p.tokens[j].raw in {":", "::"}:
            part = p._next_non_newline_index(j+1)
            if p.tokens[j].end_offset != p.tokens[part].offset and _boundary(p, part):
                _issue(p, j, "Incomplete qualified name")
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _issue(p, i, "Expected a numeric translation")
        if p.tokens[j].type == T.STRING:
            if not closed_string(p.tokens[j].raw):
                _issue(p, j, "Unterminated name")
            quoted = True
    try:
        value = argument(p, _KEYS, key, "a numeric translation", numeric=True)
    except ParseError as error:
        error.recovery_end = error.recovery_limit = _recovery_end(p, end)
        raise
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _option(p, key):
    i = p._next_non_newline_index()
    if not head(p, i, {key}) or _boundary(p, i):
        _issue(p, i, "Expected " + key)
    p.pos = i + 1
    j = p._next_non_newline_index()
    values = []
    if key == "LIST":
        values.append(_name(p, j))
        while not _boundary(p, j := p._next_non_newline_index()) and not head(p, j, _KEYS):
            values.append(_name(p, j))
    elif key == "DEVICELAYER":
        values.append(_name(p, j, layer=True))
    elif key in _PATHS:
        values.append(_path(p, j, key))
    elif key == "BUSDELIM":
        t = p.tokens[j]
        if t.type != T.STRING or not closed_string(t.raw) or _boundary(p, j):
            _issue(p, j, "Expected a quoted bus delimiter")
        p.pos = j + 1
        values.append(p._finish_node(ast.StringLiteral(t.value), j))
    elif key in {"DX", "DY"}:
        values.append(_translation(p, j, key))
    return p._finish_node(ast.GeometryOption(key, values), i)


def _peek(p):
    i = p._next_non_newline_index()
    if head(p, i, _KEYS) and not _boundary(p, i):
        return p.tokens[i].value
    return None


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    if tuple(words) == PRECEDENCE:
        i = p._next_non_newline_index()
        if not head(p, i, {"STATEMENT", "FILE"}) or _boundary(p, i):
            _issue(p, i, "Expected STATEMENT or FILE in PEX XCELL PRECEDENCE")
        args = [_option(p, p.tokens[i].value)]
        i = p._next_non_newline_index()
        if head(p, i, {"BEST"}) and not _boundary(p, i):
            args.append(_option(p, "BEST"))
            i = p._next_non_newline_index()
        if not _boundary(p, i):
            _issue(p, i, "Unexpected field after PEX XCELL PRECEDENCE")
        return ast.Directive(words, args, **p._loc(start))
    # The precedence example uses an unquoted trailing star only with these modes.
    i = p._next_non_newline_index()
    listed = _peek(p) == "LIST"
    pattern = (not listed and p.tokens[i].type == T.IDENT and p.tokens[i+1].raw == "*"
               and p.tokens[i].end_offset == p.tokens[i+1].offset and "?" not in p.tokens[i].raw)
    args = [_option(p, "LIST") if listed else _name(p, i, pattern=pattern)]
    mode = _peek(p)
    if pattern:
        if (mode not in {"IDEAL", "PRIMITIVE", "PCDEF"}
                or p.tokens[i+1].end_offset == p.tokens[p._next_non_newline_index()].offset):
            _issue(p, i+1, "Expected a separate XCELL mode after wildcard")
        args.append(_option(p, mode))
        if mode == "PRIMITIVE":
            args.append(_option(p, "IDEAL"))
        elif mode == "PCDEF" and _peek(p) == "INTRINSIC":
            args.append(_option(p, "INTRINSIC"))
    elif mode in _MODES or mode in _IMPORT and not listed:
        args.append(_option(p, mode))
        if mode == "PCDEF":
            # The seed layer may precede or follow the flags.
            remaining = _PCDEF.copy()
            while (key := _peek(p)) in remaining:
                args.append(_option(p, key))
                remaining.remove(key)
        elif mode == "PRIMITIVE" or mode in _IMPORT:
            gds = mode in _IMPORT or _peek(p) == "GDS"
            if gds:
                args.append(_option(p, "GDS"))
            if _peek(p) == "MAP":
                args.append(_option(p, "MAP"))
            if mode == "PRIMITIVE":
                if gds and not listed and _peek(p) == "BUSDELIM":
                    args.append(_option(p, "BUSDELIM"))
            elif _peek(p) == "DX":
                args.extend((_option(p, "DX"), _option(p, "DY")))
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field in PEX XCELL")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption):
            for value in arg.arguments:
                if arg.kind == "DEVICELAYER":
                    yield "layer", value
                elif arg.kind in {"DX", "DY"}:
                    yield "scalar", value
                else:
                    yield "literal", value
        else:
            yield "literal", arg


def _text(value):
    return value.value if isinstance(value, ast.StringLiteral) else value.name


def validate(v, node, scope):
    lookup = None
    for role, value in fields(node):
        if role == "scalar":
            if lookup is None:
                lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
            v._validate_value(value, scope, context="scalar")
            constant_number(value, lookup=lookup, on_error=v.error, require_finite=True)
        elif not _text(value):
            v.error(_INVALID, "Expected a nonempty XCELL operand", value)
        elif role == "layer":
            v._warn_unknown_layer("semantic.reference.undefined", _text(value), value, scope, named=True)
    for option in node.arguments[1:]:
        if option.kind == "BUSDELIM":
            value, = option.arguments
            if value.value and len(value.value) != 2:
                v.error(_INVALID, "BUSDELIM requires two characters", value)
        elif option.kind in {"GDS", "MAP"}:
            path, = option.arguments
            if isinstance(path, ast.TraceName) and "/" in path.name:
                v.error(_INVALID, "Quote filenames containing '/'", path)


def finish(v, statements):
    # Layout imports may share one MAP, even when the provider follows the use.
    maps, required = {}, []
    precedence = set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        if tuple(node.keywords) == PRECEDENCE:
            if level := coverage(precedence, region):
                (v.error if level == 2 else v.warning)(
                    "semantic.pex.duplicate_xcell_precedence", "Repeated PEX XCELL PRECEDENCE", node.arguments[0])
            precedence.add(region)
            continue
        need = None
        for option in node.arguments[1:]:
            if option.kind in _IMPORT or option.kind == "BUSDELIM":
                need = option
            elif option.kind == "MAP":
                value, = option.arguments
                name = _text(value)
                if name:
                    others = (r for r, path in maps.items() if path != name)
                    if level := coverage(others, region):
                        (v.error if level == 2 else v.warning)(
                            "semantic.pex.xcell_map", "Conflicting XCELL map files", value)
                    if maps.setdefault(region, name) != name:
                        maps[region] = None
                need = None
                break
        if need:
            required.append((need, region))
    for site, region in required:
        level = coverage(maps, region)
        if level < 2:
            (v.warning if level else v.error)(
                "semantic.directive.missing_argument", "Expected an XCELL map file", site)
