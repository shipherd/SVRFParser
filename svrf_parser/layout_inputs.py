"""Parse layout database inputs and source/layout top-cell names."""

from . import ast, directive_scalars
from .command_dictionary import layout_system_contract, match_tokens
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, no_extra_field, scalar_end
from .modifiers import QuotedScalar
from .numeric_expression import constant_number, integral_literal, integral_operand
from .result_magnification import magnification_arguments
from .scalar_values import scoped_lookup
from .tokens import TokenType as T

PATH, PRIMARY, MAGNIFY, SYSTEM = (("LAYOUT", k) for k in ("PATH", "PRIMARY", "MAGNIFY", "SYSTEM"))
PATH2, PRIMARY2, SYSTEM2, BUMP2 = (("LAYOUT", k) for k in ("PATH2", "PRIMARY2", "SYSTEM2", "BUMP2"))
PLACEMENT = ("LAYOUT", "PLACEMENT", "MULTIPLE")
SOURCE_PATH, SOURCE_PRIMARY, SOURCE_SYSTEM = (("SOURCE", k) for k in ("PATH", "PRIMARY", "SYSTEM"))
PATHS, PRIMARIES, SYSTEMS = {PATH, PATH2}, {PRIMARY, PRIMARY2, SOURCE_PRIMARY}, {SYSTEM, SYSTEM2}
CONFIG_SYSTEMS = SYSTEMS | {SOURCE_SYSTEM}
PATH_MULTIPLES = {(*PATH, k, "MULTIPLE"): f"PATH_{k}_MULTIPLE" for k in ("WIDTH", "EXTENSION")}
MULTIPLE_HEAD = {name: words for words, name in PATH_MULTIPLES.items()}
CONSTANT_UNITS = {PLACEMENT, BUMP2, *PATH_MULTIPLES}
HEADS = {*PATHS, *PRIMARIES, SOURCE_PATH, MAGNIFY, *CONSTANT_UNITS}
_FILE_KEYS = {"BUMP", "MAG", "MAGX", "MAGY", "PREC", "GOLDEN", "STDIN"}
_AXES = {"MAGX", "MAGY"}
_BAD = "semantic.directive.invalid_value"


def _next_expression(p, i):
    if p._segmenter.starts_infix_line(i):
        return True
    if i == p.pos:
        return False
    end = atom_end(p, i)
    if end is None or end <= i:
        return False
    t = p.tokens[end]
    return (t.raw in {"?", "+", "-", "*", "/", "%", "^", "==", "!=", "<", "<=", ">", ">=", "&&", "||"}
            and (t.offset != p.tokens[end-1].end_offset or p.tokens[i].type == T.NUMBER))


def _input_name_end(p, i, path):
    t = p.tokens[i]
    if (t.type not in {T.IDENT, T.NUMBER, T.STRING} and t.raw not in
            ({"$", "/", ".", "~", "\\", "%", "-", "+"} if path else {"*", "$"})) or p._field_definition(i):
        return None
    return i+1 if t.type == T.STRING else p._compact_field_end(i, path=path)


def _name(p, i, *, path, required):
    end = _input_name_end(p, i, path)
    if end is None:
        return None
    t = p.tokens[i]
    if (end == i+1 and t.type == T.IDENT and p._field_starts_statement(i)) or _next_expression(p, i):
        # A required compact name like 23-Die can wrap without becoming subtraction.
        # After a complete path, require a file option to distinguish it from arithmetic.
        option = path and _key(p, end, _FILE_KEYS - {"STDIN"})
        compact = t.type == T.NUMBER and end > i+1 and (
            option or required and any(k.type == T.IDENT or (not path and k.raw == "*") for k in p.tokens[i+1:end]))
        if not compact and not (option and i == p.pos and t.type == T.IDENT):
            return None
    p.pos = end
    name = ast.StringLiteral(t.value) if t.type == T.STRING else ast.TraceName("".join(k.raw for k in p.tokens[i:end]))
    return p._finish_node(name, i)


def _key(p, i, keys):
    return head(p, i, keys) and p._compact_field_end(i, path=True) == i+1


def _file_option(p, i, keys):
    if not _key(p, i, keys):
        return False
    if not _next_expression(p, i):
        return True
    # BUMP -2 continues the file; a separate subtraction (BUMP - 2) need not.
    sign = p.tokens[i+1]
    if p.tokens[i].value in {"STDIN", "GOLDEN"} or sign.raw not in {"+", "-"}:
        return False
    operand = p.tokens[i+2]
    if operand.type != T.NEWLINE and sign.end_offset == operand.offset:
        return operand.type in {T.NUMBER, T.IDENT} or operand.raw in {"(", "$"}
    # A second operand on the same row disambiguates a wrapped PREC with a split sign.
    if p.tokens[i].value != "PREC":
        return False
    j = p._next_non_newline_index(i+2)
    if p.tokens[j].type != T.NUMBER and p.tokens[j].raw != "(":
        return False
    end = atom_end(p, j)
    return end is not None and p.tokens[end].raw not in {"+", "-"} and _precision_tail(p, end)


def _precision_tail(p, i):
    # A following bare identifier (or a number with a file suffix) starts a filename.
    t = p.tokens[i]
    if i != p.pos and _next_expression(p, i):
        return False
    if t.type == T.NUMBER:
        return p._compact_field_end(i, path=True) == i+1
    return t.raw in {"(", "+", "-"} and (t.raw == "(" or p.tokens[i+1].type == T.NUMBER)


def _unit_statement(p, i):
    if p.tokens[i].type != T.IDENT or p.tokens[i+1].raw in {":", "::"}:
        return False
    if p.tokens[i-1].type == T.NEWLINE:
        return p._field_starts_statement(i)
    # An inline single keyword can itself be the name of a scalar.
    command = match_tokens(p.tokens, i)
    return command is not None and command[1] > i+1


def _unit_value(p, keys, op, *, required=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if required and (_unit_statement(p, i) or p._field_definition(i)):
        directive_scalars.issue(p, i, "PREC requires a numeric value")
    # Bound recovery for a dangling sign or a malformed numeric group.
    end = None
    if (t.type == T.NUMBER or t.raw in {"(", "+", "-"}) and not p._field_definition(i) and (
            i == p.pos or not p._segmenter.starts_infix_line(i)):
        end = scalar_end(p, i, _unit_statement)
        if end is None:
            j = p._next_non_newline_index(i+1) if t.raw in {"+", "-"} else i
            directive_scalars.issue(p, j if p.tokens[j].raw == "(" else i, "Expected a numeric layout value")
    try:
        return argument(p, keys, op, "a numeric value", numeric=True, keep_next=True, optional=not required)
    except ParseError as error:
        if end is not None:
            error.recovery_end = error.recovery_limit = end
        raise


def _paths(p, node, keys):
    args = node.arguments
    current = None
    while True:
        i = p._next_non_newline_index()
        if _file_option(p, i, keys):
            k = p.tokens[i].value
            p.pos = i+1
            vals = []
            if k not in {"STDIN", "GOLDEN"}:
                j = p._next_non_newline_index()
                if k == "MAG" and _key(p, j, {"AUTO"}):
                    p.pos = j+1
                    k = "MAG AUTO"
                elif k == "PREC":
                    vals.append(_unit_value(p, keys | {"AUTO"}, k, required=True))
                    if _precision_tail(p, p._next_non_newline_index()):
                        value = _unit_value(p, keys, k)
                        if value is not None:
                            vals.append(value)
                else:
                    vals.append(argument(p, keys | {"AUTO"}, k, "a numeric value", numeric=True, keep_next=True))
            f = p._finish_node(ast.GeometryOption(k, vals), i)
            if k == "STDIN":
                current = None
            if current is None:
                args.append(f)
            else:
                current.options.append(f)
                p._finish_node(current, first)
        else:
            name = _name(p, i, path=True, required=not args)
            if name is None:
                break
            first = i
            current = p._finish_node(ast.LayoutInputFile(name, []), i)
            args.append(current)


def _source_paths(p, node):
    sites = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        end = _input_name_end(p, i, True)
        if end is None or (t.type == T.IDENT and end == i + 1
                and (p._field_starts_statement(i) or i != p.pos and p._segmenter.starts_infix_line(i))):
            break
        p.pos = end
        value = QuotedScalar(t.value) if t.type == T.STRING else "".join(k.raw for k in p.tokens[i:end])
        node.arguments.append(value)
        sites.append(p._finish_node(ast.TraceName(value), i))
    node._argument_sites = tuple(sites)


def parse(p, words, end):
    node = ast.Directive(keywords=words, **p._loc(p._cur()))
    p.pos = end
    words = tuple(words)
    if words == SOURCE_PATH:
        _source_paths(p, node)
    elif words in CONSTANT_UNITS:
        op = " ".join(words)
        value = _unit_value(p, (), op)
        if value is not None:
            node.arguments.append(value)
        no_extra_field(p, op)
    elif words == MAGNIFY:
        node.arguments = magnification_arguments(p, "LAYOUT MAGNIFY", allow_auto=True)
        no_extra_field(p, "LAYOUT MAGNIFY")
    elif words in PRIMARIES:
        if (name := _name(p, p._next_non_newline_index(), path=False, required=words != SOURCE_PRIMARY)) is not None:
            node.arguments.append(name)
        no_extra_field(p, " ".join(words))
    else:
        _paths(p, node, _FILE_KEYS if words == PATH else _FILE_KEYS - {"STDIN"})
    p._attach_embedded_include_continuation(node)
    return node


def fields(node):
    for item in node.arguments:
        if isinstance(item, (ast.LayoutInputFile, ast.GeometryOption)):
            options = item.options if isinstance(item, ast.LayoutInputFile) else (item,)
            for f in options:
                role = "RATIO" if f.kind == "PREC" and len(f.arguments) == 2 else f.kind
                yield from ((role, x) for x in f.arguments)
        elif tuple(node.keywords) == MAGNIFY:
            yield "MAG", item
        elif tuple(node.keywords) in CONSTANT_UNITS and not isinstance(item, ast.Include):
            yield "MULTIPLE", item


def validate(v, node, scope):
    args, words = node.arguments, tuple(node.keywords)
    if words == SOURCE_PATH:
        if not args:
            v.error("semantic.directive.missing_argument", "SOURCE PATH requires a filename", node)
        for i, name in enumerate(args):
            if isinstance(name, str) and not name:
                v.error(_BAD, "Expected a nonempty source filename", node.argument_site(i))
        return
    if not args:
        if words != SOURCE_PRIMARY:
            v.error("semantic.directive.missing_argument", "Expected a layout input argument", node)
        return
    if isinstance(args[0], ast.Include):
        return
    if words in CONSTANT_UNITS:
        value = args[0]
        previous = len(v.diagnostics)
        number = constant_number(value, on_error=v.error)
        if len(v.diagnostics) == previous and (
                number is None or number <= 0 or not number.is_integer() or not integral_literal(value)):
            v.error(_BAD, "Expected a positive integer constant in database units", value)
        return
    if words in PRIMARIES:
        if words == SOURCE_PRIMARY:
            return
        name = args[0]
        if isinstance(name, ast.TraceName) and "*" in name.name:
            v.error("semantic.layout_input.wildcard", "Enclose a top-cell wildcard in quotation marks", name)
        elif isinstance(name, ast.StringLiteral) and not name.value:
            v.error(_BAD, "Expected a nonempty top-cell name", name)
        return
    if words == MAGNIFY:
        scalar = not isinstance(args[0], ast.GeometryOption)
        seen = set()
        for f in args:
            if not isinstance(f, ast.GeometryOption):
                continue
            k = f.kind
            conflict = k != "PLACE" if scalar else k == "PLACE" or "AUTO" in seen or (k == "AUTO" and bool(seen))
            if k in seen or conflict:
                v.error(_BAD, "Repeated or incompatible layout magnification option", f)
            seen.add(k)
    elif words in PATHS:
        stdin = False
        for i, item in enumerate(args):
            is_stdin = isinstance(item, ast.GeometryOption) and item.kind == "STDIN"
            if stdin or (i and is_stdin):
                v.error("semantic.layout_input.stdin", "STDIN must be the only layout path argument", item)
            elif isinstance(item, ast.GeometryOption) and item.kind != "STDIN":
                v.error("semantic.layout_input.filename", "A file option needs a preceding filename", item)
            stdin |= is_stdin
            if not isinstance(item, ast.LayoutInputFile):
                continue
            if isinstance(item.path, ast.StringLiteral) and not item.path.value:
                v.error(_BAD, "Expected a nonempty layout filename", item.path)
            seen = set()
            for f in item.options:
                k = f.kind.split()[0]
                if k in seen or k == "MAG" and seen.intersection(_AXES) or k in _AXES and "MAG" in seen:
                    v.error(_BAD, "Repeated or incompatible option for this layout file", f)
                seen.add(k)
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for role, value in fields(node):
        v._validate_value(value, scope, context="scalar")
        ratio = role == "RATIO"
        x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=ratio)
        if x is not None and role != "BUMP" and (
                x <= 0 or ratio and (not x.is_integer() or not integral_operand(value, lookup))):
            msg = "Expected a positive integer precision ratio" if ratio else "Expected a positive layout factor"
            v.error(_BAD, msg, value)


def validate_system(v, node):
    values = node.keywords[2:] + node.arguments
    problem = layout_system_contract(values, secondary=tuple(node.keywords[:2]) == SYSTEM2)
    if problem:
        i, suffix = problem
        j = i - (len(node.keywords) - 2)
        site = node.argument_site(j) if 0 <= j < len(node.arguments) else node
        v.error("semantic.directive." + suffix, "Expected a layout format with an optional supported, quoted OpenAccess version", site)
