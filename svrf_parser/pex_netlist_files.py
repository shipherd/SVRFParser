"""PEX NETLIST selection, position output and bracketed postprocessing."""

from . import ast, rectangles, text_selection
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .preprocessor_guards import compatible, configuration_rows
from .rule_groups import closed_string
from .tokens import TokenType as T

SELECT = ("PEX", "NETLIST", "SELECT", "FILE")
POSITION = ("PEX", "NETLIST", "POSITION", "FILE")
POSTPROCESS = ("PEX", "NETLIST", "POSTPROCESS")
HEADS = {SELECT, POSITION, POSTPROCESS}

_SHAPE = "semantic.directive.argument_shape"
_INVALID = "semantic.directive.invalid_value"


def _prefix_operation(p, op):
    # Count inputs after the full operator (e.g. NOT INSIDE), not after NOT.
    if not p._field_starts_statement(op):
        return False
    kind, _, end = p._segmenter.expression_head(op)
    right = atom_end(p, p._next_non_newline_index(end if kind else op + 1))
    return (right is not None and atom_end(p, right) is not None
            and not head(p, right, p._segmenter.config.modifier_starters)
            and not p._field_definition(right) and not p._field_starts_statement(right))


def _boundary(p, i, *, filename=False):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.raw == "(":
        return p._segmenter.starts_infix_line(i)
    if p._field_definition(i):
        return True
    # A command word can also be the first component of a compact path.
    if t.type == T.IDENT and p._compact_field_end(i, path=True) == i + 1 and p._field_starts_statement(i):
        return True
    # After a complete field, $name can be the left input of an operation.
    if not filename and t.raw == "$" and t.end_offset == p.tokens[i+1].offset:
        i += 1
        t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING, T.NUMBER}:
        return False
    op = atom_end(p, i)
    if (op is None or p.tokens[op].type != T.IDENT or p.tokens[op+1].raw in {":", "::"}
            or p._field_definition(op)):
        return False
    word = p.tokens[op].value
    seg = p._segmenter
    kind, words, end = seg.expression_head(op)
    if not kind:
        end = op + 1
    arg = p._next_non_newline_index(end)
    if word == "SIZE":
        return head(p, arg, {"BY"})
    if word == "RECTANGLE" or words == ("NOT", "RECTANGLE"):
        return rectangles.postfix(p, end)
    if word == "HOLES" and head(p, arg, {"INNER", "EMPTY", "SINGULAR"}):
        return True
    last = p.tokens[end-1].value
    if last in {"COPY", "DONUT", "HOLES"}:
        # COPY can precede a nested operation, but an infix needs its left input.
        if not filename and p.tokens[arg].type == T.IDENT and p.tokens[arg+1].raw not in {":", "::"}:
            if p.tokens[arg].value in seg.config.infix_words or (last != "COPY" and p._field_starts_statement(arg)):
                return True
        return (not seg.can_start_expression_token(p.tokens[arg]) or p._field_definition(arg)
                or arg > end and (seg.starts_line_statement_at(arg) or seg.starts_operation_at(arg)))
    # A comparison immediately after the full selector needs the preceding layer.
    comparisons = seg.config.comparison_symbols
    if kind == "neighbor" and not filename:
        return True  # WITH NEIGHBOR allows a second layer before the count.
    if kind in {"selection", "width", "neighbor"} or last == "ANGLE":
        return p.tokens[arg].raw in comparisons
    if kind in {"net_names", "text"}:
        # Prefix NET and WITH TEXT require a name, possibly wrapped or wildcarded.
        after = atom_end(p, arg)
        if not filename or after is None:
            return True
        name = p._next_non_newline_index(after)
        if p.tokens[name].raw == "?":
            return False
        return (p.tokens[name].type not in {T.IDENT, T.STRING, T.NUMBER}
                or p._field_definition(name) or p._field_starts_statement(name)
                or name != after and seg.starts_infix_line(name)
                or kind == "text" and head(p, name, text_selection.HEADS))
    if word == "AND":
        if p.tokens[arg].raw in comparisons:
            return True
        right = atom_end(p, arg)
        if filename and right is not None and p.tokens[right].raw in comparisons:
            return False  # Single-layer prefix AND with a polygon count.
    if next_field_infix(p, i) or (word in {"NET", "WITH"} and kind not in {None, "primary"}):
        return not filename or not _prefix_operation(p, op)
    return False


def _bad_field(p, i, message):
    end = i
    unclosed = False
    while p.tokens[end].type != T.NEWLINE and not _boundary(p, end):
        token = p.tokens[end]
        if token.raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is None:
                unclosed = True
            else:
                end = close
        elif token.type in {T.IDENT, T.NUMBER} or token.raw in {"$", "/", ".", "~", "\\", "%"}:
            # Neither a keyword component nor the brace in ${name} ends the field.
            end = p._compact_field_end(end, path=True) - 1
        # An unfinished command may have wrapped flags, but not another declaration.
        end = p._next_non_newline_index(end + 1) if unclosed else end + 1
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _command(p, i):
    if p.tokens[i].raw != "[":
        _bad_field(p, i, "Expected a bracketed PEX NETLIST POSTPROCESS command")
    close = p._segmenter.closing_bracket(i)
    if close is None:
        _bad_field(p, i, "Unclosed PEX NETLIST POSTPROCESS command")
    start = p._next_non_newline_index(i + 1)
    if start == close:
        _bad_field(p, close, "Expected a postprocessing command")
    end = close
    while p.tokens[end - 1].type == T.NEWLINE:
        end -= 1
    # This is shell syntax, not SVRF expressions. Preserve quoting and adjacency.
    command = p._finish_node(ast.OperationClause(p._verbatim_tokens(start, end)), start, end)
    p.pos = close + 1
    return p._finish_node(ast.BracketExpr([command]), i)


def _file(p, i, position):
    if position and head(p, i, {"YES", "NO"}) and p._compact_field_end(i, path=True) == i + 1:
        p.pos = i + 1
        return p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i)
    if p.tokens[i].type == T.STRING and not closed_string(p.tokens[i].raw):
        _bad_field(p, i, "Unterminated netlist filename")
    value = p._literal_field(path=True)
    if value is None:
        _bad_field(p, i, "Expected a netlist filename")
    name = ast.StringLiteral(str(value)) if p.tokens[i].type == T.STRING else ast.TraceName(value)
    return p._finish_node(name, i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    kind = tuple(words)
    args = []
    if kind == POSTPROCESS:
        args.append(_command(p, p._next_non_newline_index()))
    while not _boundary(p, i := p._next_non_newline_index(), filename=not args):
        # Preserve the existing semantic arity check for POSITION FILE.
        if args and kind != POSITION:
            _bad_field(p, i, "Unexpected field after " + " ".join(words))
        args.append(_file(p, i, kind == POSITION))
    return ast.Directive(words, args, **p._loc(start))


def _missing_env_name(path):
    # Only a component-leading dollar introduces a pathname variable.
    for part in path.split("/"):
        if part == "$" or (part.startswith("${") and part.find("}", 2) <= 2):
            return True
    return False


def validate(v, node, scope):
    args = node.arguments
    if tuple(node.keywords) == POSITION and len(args) != 1:
        v.error(_SHAPE, "PEX NETLIST POSITION FILE expects exactly one value", node)
    elif not args:
        v.error("semantic.directive.missing_argument", "Expected a netlist filename", node)
    elif isinstance(args[0], (ast.StringLiteral, ast.TraceName)):
        path = args[0].value if isinstance(args[0], ast.StringLiteral) else args[0].name
        if not path:
            v.error(_INVALID, "Expected a nonempty netlist filename", args[0])
        elif _missing_env_name(path):
            v.error(_INVALID, "Expected an environment variable name in netlist filename", args[0])
    elif isinstance(args[0], ast.BracketExpr):
        command, = args[0].items
        if command.text in {'""', "''"}:
            v.error(_INVALID, "Expected a nonempty postprocessing command", command)


def finish(v, statements):
    """SELECT FILE and PRUNE conflict in either order on a shared path."""
    selected, pruned = set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        if tuple(node.keywords) == SELECT and node.arguments:
            selected.add(region)
        elif tuple(node.keywords) == ("PEX", "NETLIST"):
            for arg in node.arguments:
                if isinstance(arg, ast.GeometryOption) and arg.kind == "PRUNE":
                    pruned.append((arg, region))
                    break
    for site, region in pruned:
        if any(compatible(owner, region) for owner in selected):
            v.error(_SHAPE, "PRUNE conflicts with PEX NETLIST SELECT FILE", site)
