"""Net selectors shared by PEX extraction lists and XACT LEF/DEF modes."""

from . import ast, neighbor, rectangles
from .drc_print import _postfix, _statement
from .exceptions import ParseError
from .lexer import Lexer
from .measurement_fields import atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, ascii_name_key, name_from_span
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


XACT = ("PEX", "XACT", "LEFDEF")
EXCLUDE = ("PEX", "EXTRACT", "EXCLUDE")
INCLUDE = ("PEX", "EXTRACT", "INCLUDE")
HEADS = {XACT, EXCLUDE, INCLUDE}
_MODES = {"IGNORE", "DISTRIBUTE"}
_NAMES = {"LAYOUTNAMES", "SOURCENAMES"}
_LEVELS = {"TOPLEVEL", "RECURSIVE"}
_OPTIONS = _NAMES | _LEVELS
_HOLES_FLAGS = {"INNER", "EMPTY", "SINGULAR", "ALSO", "PRECISE"}


def _qualifier(p, i, wrap):
    # EXTRACT can wrap before a qualifier, never between it and its component.
    sep = p._next_non_newline_index(i + 1) if wrap else i + 1
    return sep if p.tokens[sep].raw in {":", "::"} else None


def _name_end(p, i, wrap=False):
    while (sep := _qualifier(p, i, wrap)) is not None:
        if p.tokens[sep+1].type not in NAME_PART_TYPES:
            return sep
        if (p.tokens[i].end_offset == p.tokens[sep].offset
                and p.tokens[sep].end_offset != p.tokens[sep+1].offset):
            return sep
        i = sep + 1
    return i + 1


def _boundary(p, i, wrap=False):
    t = p.tokens[i]
    # Don't let a dangling qualifier join a following definition to this field.
    qualified = t.type in NAME_PART_TYPES and _qualifier(p, i, wrap) is not None
    if qualified and p.tokens[_name_end(p, i, wrap)].raw in {":", "::"}:
        return False
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and not qualified and p._field_starts_statement(i))


def _selection_postfix(p, op, words, end):
    # A complete prefix can put bounds and flags before its own layer.
    stop = end
    while True:
        arg = p._next_non_newline_index(stop)
        if p.tokens[arg].raw in p._segmenter.config.comparison_symbols:
            stop = scalar_end(p, p._next_non_newline_index(arg+1), _statement)
            if stop is None:
                return True
        elif words == ("HOLES",) and head(p, arg, _HOLES_FLAGS):
            stop = arg+1
        elif words[-1] == "NEIGHBOR" and head(p, arg, {"SPACE"}):
            stop = arg+1
        else:
            break
    if stop == end and words[-1] not in {"HOLES", "DONUT"}:
        return False
    if (_statement(p, arg) or atom_end(p, arg) is None
            or arg != stop and p._segmenter.starts_infix_line(arg)):
        return True
    # A remaining NEIGHBOR field may be another option instead of a layer.
    return words[-1] == "NEIGHBOR" and not neighbor.separate(p, op, op, after_selection=True)


def _net_boundary(p, i, wrap):
    t = p.tokens[i]
    if t.type in NAME_PART_TYPES:
        op = _name_end(p, i, wrap)
        if p.tokens[op].raw in {":", "::"}:
            return False
        if _statement(p, i):
            return True
    elif t.raw == "(":
        op = atom_end(p, i)
    else:
        return t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
    if (op is None or p.tokens[op].type != T.IDENT
            or _qualifier(p, op, wrap) is not None or p._field_definition(op)):
        return False
    if t.type == T.IDENT and t.value == "WITH" and op == i+1 and p.tokens[op].value == "LENGTH":
        return True
    # Multiword postfix heads need not start with a generic infix word.
    kind, words, end = p._segmenter.expression_head(op)
    if kind in {"selection", "width", "neighbor"} or words in {("WITH", "LENGTH"), ("WITH", "AREA")}:
        if _qualifier(p, end-1, wrap) is not None:
            return False
        return _selection_postfix(p, op, words, end)
    if words == ("NOT", "ANGLE"):
        return p.tokens[p._next_non_newline_index(end)].raw in p._segmenter.config.comparison_symbols
    if words in {("NET",), ("WITH", "TEXT"), ("WITH", "EDGE")}:
        arg = p._next_non_newline_index(end)
        after = atom_end(p, arg)
        if after is not None and not _statement(p, arg):
            following = p._next_non_newline_index(after)
            if (p.tokens[following].type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}
                    or p.tokens[following].raw == "}" or _statement(p, following)):
                return True
    if _postfix(p, op):
        return True
    if p.tokens[op].value == "RECTANGLE":
        return rectangles.postfix(p, op+1)
    if t.raw == "(":
        return p.tokens[op].value in p._segmenter.config.infix_words
    if not next_field_infix(p, i):
        return False
    # A complete prefix operation needs no input from the open net list.
    from .layout_input_layers import _prefix_operation
    if words == ("NOT", "RECTANGLE"):
        return rectangles.postfix(p, end)
    return not _prefix_operation(p, op)


def _issue(p, i, message, wrap=False, *, net_list=False):
    boundary = _net_boundary if net_list else _boundary
    end = i
    while not boundary(p, end, wrap):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif net_list and p.tokens[end].raw == "(":
            end = (atom_end(p, end) or end+1) - 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end, wrap) - 1
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _key(p, i, choices, wrap):
    return head(p, i, choices) and _qualifier(p, i, wrap) is None


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    extract = tuple(words) in (INCLUDE, EXCLUDE)

    def issue(i, message):
        _issue(p, i, message, extract, net_list=True)

    reserved = _OPTIONS if extract else _MODES
    args = []
    for choices in ((_NAMES, _LEVELS) if extract else (_MODES,)):
        i = p._next_non_newline_index()
        if _key(p, i, choices, extract) and not _net_boundary(p, i, extract):
            p.pos = i + 1
            args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
        elif not extract:
            issue(i, "Expected IGNORE or DISTRIBUTE")
    selectors = len(args)
    while not _net_boundary(p, i := p._next_non_newline_index(), extract):
        t = p.tokens[i]
        if t.type not in NAME_PART_TYPES or _key(p, i, reserved, extract):
            issue(i, "Expected a net name")
        end = _name_end(p, i, extract)
        if p.tokens[end].raw in {":", "::"}:
            issue(end, "Incomplete qualified net name")
        for j in range(i, end):
            if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
                issue(j, "Unterminated net name")
            if p.tokens[j].type == T.IDENT and "?" in p.tokens[j].raw:
                issue(j, "Quote wildcard net names")
        p.pos = end
        if t.type == T.STRING and end == i + 1:
            field = ast.StringLiteral(t.value)
        elif end == i + 1:
            field = ast.TraceName(t.raw)
        else:
            field = ast.TraceName("".join(token.raw for token in p.tokens[i:end] if token.type != T.NEWLINE))
        args.append(p._finish_node(field, i))
    if len(args) == selectors:
        issue(i, "Expected a net name")
    return ast.Directive(words, args, **p._loc(start))


def _text(net):
    return net.name if isinstance(net, ast.TraceName) else net.value


def _mode_key(net):
    name = _text(net)
    # Only a TraceName retains quotes and escapes around individual components.
    if isinstance(net, ast.TraceName) and ('"' in name or "'" in name):
        tokens = Lexer(name).tokens()
        name = name_from_span(tokens, 0, len(tokens)-1, preserve_case=True)
    return ascii_name_key(name)


def validate(v, node, scope):
    extraction = tuple(node.keywords) != XACT
    recursive = False
    for net in node.arguments:
        if isinstance(net, ast.GeometryOption):
            recursive = net.kind == "RECURSIVE"
            continue
        name = _text(net)
        if not name:
            message = "Expected a nonempty net name"
        elif recursive and "/" in name:
            message = "RECURSIVE cannot select a net by path"
        elif extraction and "?" in name.rpartition("/")[0]:
            message = "Wildcards are only allowed in the final net name"
        else:
            continue
        v.error("semantic.directive.invalid_value", message, net)


def finish(v, statements):
    rows = [(node.arguments, region) for node, region, certain in configuration_rows(statements, v.symbol_table.guards)
            if certain and isinstance(node, ast.Directive) and tuple(node.keywords) == XACT]
    if len({args[0].kind for args, _ in rows}) < 2:
        return
    seen = {}
    for args, region in rows:
        ignore = args[0].kind == "IGNORE"
        for net in args[1:]:
            key = _mode_key(net)
            if not key:
                continue
            opposite = seen.get((key, not ignore))
            if opposite and (level := coverage(opposite, region)):
                (v.error if level == 2 else v.warning)(
                    "semantic.pex.xact_lefdef_conflict", "Conflicting LEFDEF modes for the same net", net)
            seen.setdefault((key, ignore), set()).add(region)
