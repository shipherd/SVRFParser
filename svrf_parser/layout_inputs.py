"""Parse layout database inputs and source/layout top-cell names."""

from . import ast
from .command_dictionary import layout_system_contract
from .measurement_fields import argument, atom_end, head, no_extra_field
from .modifiers import QuotedScalar
from .result_magnification import magnification_arguments
from .scalar_values import constant_number, scoped_lookup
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


def _name(p, i, *, path):
    end = _input_name_end(p, i, path)
    if end is None:
        return None
    t = p.tokens[i]
    if (end == i+1 and t.type == T.IDENT and p._field_starts_statement(i)) or _next_expression(p, i):
        # A same-line file option disambiguates an otherwise reserved filename.
        if not (path and i == p.pos and t.type == T.IDENT and _key(p, end, _FILE_KEYS - {"STDIN"})):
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
    return (p.tokens[i].value not in {"STDIN", "GOLDEN"} and sign.raw in {"+", "-"}
            and sign.end_offset == p.tokens[i+2].offset and
            (p.tokens[i+2].type in {T.NUMBER, T.IDENT} or p.tokens[i+2].raw in {"(", "$"}))


def _precision_tail(p, i):
    # A following bare identifier (or a number with a file suffix) starts a filename.
    t = p.tokens[i]
    if i != p.pos and _next_expression(p, i):
        return False
    if t.type == T.NUMBER:
        return p._compact_field_end(i, path=True) == i+1
    return t.raw in {"(", "+", "-"} and (t.raw == "(" or p.tokens[i+1].type == T.NUMBER)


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
                else:
                    vals.append(argument(p, keys | {"AUTO"}, k, "a numeric value", numeric=True, keep_next=True))
                    if k == "PREC" and _precision_tail(p, p._next_non_newline_index()):
                        value = argument(p, keys, k, "a denominator", numeric=True, keep_next=True, optional=True)
                        if value is not None:
                            vals.append(value)
            f = p._finish_node(ast.GeometryOption(k, vals), i)
            if k == "STDIN":
                current = None
            if current is None:
                args.append(f)
            else:
                current.options.append(f)
                p._finish_node(current, first)
        else:
            name = _name(p, i, path=True)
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
        value = argument(p, (), op, "a database-unit multiple", numeric=True, optional=True, keep_next=True)
        if value is not None:
            node.arguments.append(value)
        no_extra_field(p, op)
    elif words == MAGNIFY:
        node.arguments = magnification_arguments(p, "LAYOUT MAGNIFY", allow_auto=True)
        no_extra_field(p, "LAYOUT MAGNIFY")
    elif words in PRIMARIES:
        if (name := _name(p, p._next_non_newline_index(), path=False)) is not None:
            node.arguments.append(name)
        no_extra_field(p, " ".join(words))
    else:
        _paths(p, node, _FILE_KEYS if words == PATH else _FILE_KEYS - {"STDIN"})
    p._attach_embedded_include_continuation(node)
    return node


def fields(node):
    for item in node.arguments:
        if isinstance(item, ast.LayoutInputFile):
            for f in item.options:
                role = "RATIO" if f.kind == "PREC" and len(f.arguments) == 2 else f.kind
                yield from ((role, x) for x in f.arguments)
        elif isinstance(item, ast.GeometryOption):
            yield from ((item.kind, x) for x in item.arguments)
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
        if len(v.diagnostics) == previous and (number is None or number <= 0 or not number.is_integer()):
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
        x = constant_number(value, lookup=lookup, on_error=v.error)
        if x is not None and role != "BUMP" and (x <= 0 or role == "RATIO" and not x.is_integer()):
            msg = "Expected a positive integer precision ratio" if role == "RATIO" else "Expected a positive layout factor"
            v.error(_BAD, msg, value)


def validate_system(v, node):
    values = node.keywords[2:] + node.arguments
    problem = layout_system_contract(values, secondary=tuple(node.keywords[:2]) == SYSTEM2)
    if problem:
        i, suffix = problem
        j = i - (len(node.keywords) - 2)
        site = node.argument_site(j) if 0 <= j < len(node.arguments) else node
        v.error("semantic.directive." + suffix, "Expected a layout format with an optional supported, quoted OpenAccess version", site)
