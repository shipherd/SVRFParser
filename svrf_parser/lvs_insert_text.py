"""Literal SPICE insertions for the layout and source netlists."""

from . import ast, directive_scalars
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .lexer import Lexer
from .lvs_spice_option import _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key, name_from_span
from .preprocessor_guards import configuration_rows, coverage, coverage_excluding
from .rule_groups import closed_string
from .tokens import TokenType as T


INSERT = ("LVS", "SPICE", "INSERT")
HEADS = {INSERT}
_SIDES = {"LAYOUT", "SOURCE"}
_INVALID = "semantic.directive.invalid_value"


def _postfix(p, i):
    if head(p, i, {"SIZE"}):
        return head(p, p._next_non_newline_index(i + 1), {"BY"})
    return (head(p, i, p._segmenter.config.measurement_ops | {"AND"})
            and p.tokens[p._next_non_newline_index(i + 1)].raw in p._segmenter.config.comparison_symbols)


def _key(p, i, words):
    t = p.tokens[i]
    return (t.type == T.IDENT and t.value in words and atom_end(p, i) == i + 1
            and not p._field_definition(i) and not next_field_infix(p, i) and not _postfix(p, i + 1))


def _starts_statement(p, i, end, *, cell=False):
    if end is None:
        return False
    if p._field_definition(i) or _postfix(p, end):
        return True
    if not cell or not next_field_infix(p, i):
        if end == i + 1 or p.tokens[i].raw == "(":
            return directive_scalars.boundary(p, i)
        return next_field_infix(p, i)
    if end == i + 1 and p._field_starts_statement(i):
        return True
    # A required target can precede a complete prefix operation. Keep a
    # genuine infix left operand with the operation when the target is missing.
    if p.tokens[end].value == "NOT":
        op = p._next_non_newline_index(end + 1)
        if head(p, op, p._segmenter.config.measurement_ops):
            return _postfix(p, op)
    return not _prefix_operation(p, end)


def _separator(p, i):
    return p.tokens[i].type == T.SYMBOL and p.tokens[i].raw in {":", "::"}


def _name_end(p, i):
    end = i + 1
    while _separator(p, sep := p._next_non_newline_index(end)):
        part = p._next_non_newline_index(sep + 1)
        if p.tokens[part].type not in NAME_PART_TYPES:
            return sep
        # Spaced qualifiers can surround a keyword. An attached, dangling
        # separator must not capture the next statement.
        if p.tokens[sep].end_offset != p.tokens[part].offset:
            attached = p.tokens[end-1].end_offset == p.tokens[sep].offset
            if (p._field_definition(part) or (attached or part != sep + 1)
                    and _starts_statement(p, part, atom_end(p, part), cell=True)):
                return sep
        end = part + 1
    return end


def _boundary(p, i):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.raw == "(":
        return _starts_statement(p, i, atom_end(p, i))
    if t.type not in NAME_PART_TYPES:
        return False
    end = _name_end(p, i)
    return not _separator(p, end) and _starts_statement(p, i, end)


def _bad(p, i, message):
    end = i
    while True:
        # A misplaced TEXT block belongs to this error, not a standalone TEXT.
        if _key(p, end, {"TEXT"}):
            opening = p._next_non_newline_index(end + 1)
            if p.tokens[opening].type == T.SYMBOL and p.tokens[opening].raw == "[":
                end = opening
        if _boundary(p, end):
            break
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            # Do not resume on a keyword embedded in a rejected field.
            end = _name_end(p, end)
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _block(p):
    i = p._next_non_newline_index()
    if p.tokens[i].type != T.SYMBOL or p.tokens[i].raw != "[":
        _bad(p, i, "Expected a SPICE text block")
    close = p._segmenter.closing_bracket(i)
    if close is None:
        _bad(p, i, "Unclosed SPICE text block")
    # The lexer discards comments, including the entire payload.
    text = p._verbatim_tokens(i, close + 1)
    inner = text[1:-1].strip()
    if not inner.startswith("/*") or inner.find("*/", 2) != len(inner) - 2:
        _bad(p, i, "Expected a comment-wrapped SPICE text block")
    p.pos = close + 1
    return p._finish_node(ast.OperationClause(text), i)


def _cell(p):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING}:
        _bad(p, i, "Expected a subcircuit name")
    end = _name_end(p, i)
    if _separator(p, end):
        _bad(p, end, "Expected a qualified subcircuit name")
    if _starts_statement(p, i, end, cell=True) or _key(p, i, {"SUBCIRCUIT"}):
        _bad(p, i, "Expected a subcircuit name")
    for j in range(i, end):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _bad(p, j, "Unterminated subcircuit name")
        if p.tokens[j].type == T.IDENT and p.tokens[j].raw.endswith("?"):
            _bad(p, j, "Quote subcircuit names containing ?")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    raw = "".join(k.raw for k in p.tokens[i:end] if k.type != T.NEWLINE)
    return p._finish_node(ast.TraceName(raw), i)


def _text_statement(p, side, text):
    # An incomplete insert can precede a TEXT command or a layout label.
    first = p._next_non_newline_index(text + 1)
    if p.tokens[first].raw == "[":
        return None
    hit = match_tokens(p.tokens, text)
    if hit and hit[1] > text + 1:
        return text
    if p.tokens[first].type not in NAME_PART_TYPES or _boundary(p, first):
        return None
    i = p._next_non_newline_index(p._compact_field_end(first))
    erase = p.tokens[first].type == T.NUMBER and p.tokens[i].type == T.NUMBER
    for _ in range(2):
        if p.tokens[i].raw in {"+", "-"}:
            i = p._next_non_newline_index(i + 1)
        if p.tokens[i].type not in {T.NUMBER, T.IDENT} or _boundary(p, i):
            return text if erase else None
        i = p._next_non_newline_index(i + 1)
    if p.tokens[i].type in NAME_PART_TYPES and not _boundary(p, i):
        return side if p.tokens[side].value == "LAYOUT" else text
    return None


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    hit = match_tokens(p.tokens, i)
    if not _key(p, i, _SIDES) or hit and hit[0].name != "LAYOUT TEXT":
        _bad(p, i, "Expected LAYOUT or SOURCE in LVS SPICE INSERT")
    j = p._next_non_newline_index(i + 1)
    if not _key(p, j, {"TEXT"}):
        _bad(p, j, "Expected TEXT in LVS SPICE INSERT")
    following = _text_statement(p, i, j)
    if following is not None:
        _bad(p, following, "Expected SPICE text before the next statement")
    p.pos = j + 1
    kind = p.tokens[i].value + " TEXT"
    args = [p._finish_node(ast.GeometryOption(kind, [_block(p)]), i)]
    i = p._next_non_newline_index()
    if _key(p, i, {"SUBCIRCUIT"}):
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption("SUBCIRCUIT", [_cell(p)]), i))
        i = p._next_non_newline_index()
    if not _boundary(p, i):
        _bad(p, i, "Unexpected field after LVS SPICE INSERT")
    return ast.Directive(words, args, **p._loc(start))


def _name(cell):
    if isinstance(cell, ast.StringLiteral):
        return cell.value
    if '"' not in cell.name and "'" not in cell.name:
        return cell.name
    # TraceName keeps component quotes for printing, not for target identity.
    tokens = Lexer(cell.name, _svrf_only=True).tokens()
    return name_from_span(tokens, 0, len(tokens)-1, preserve_case=True)


def fields(node):
    for option in node.arguments:
        yield "literal", option.arguments[0]


def validate(v, node, scope):
    block = node.arguments[0].arguments[0]
    if not block.text[1:-1].strip()[2:-2].strip():
        v.error(_INVALID, "Expected nonempty SPICE text", block)
    if len(node.arguments) == 2:
        cell = node.arguments[1].arguments[0]
        if not _name(cell):
            v.error(_INVALID, "Expected a nonempty subcircuit name", cell)


def finish(v, statements):
    cases = {side: set() for side in _SIDES}
    inserts = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words == INSERT:
            inserts.append((node, region))
        elif words in {("LAYOUT", "CASE", "YES"), ("SOURCE", "CASE", "YES")}:
            cases[words[0]].add(region)

    exact, folded = {}, {}
    for node, region in inserts:
        side = node.arguments[0].kind.split()[0]
        name = ""
        if len(node.arguments) == 2:
            name = _name(node.arguments[1].arguments[0])
            if not name:
                continue
        same = exact.setdefault((side, name), set())
        insensitive = folded.setdefault((side, ascii_name_key(name)), set())
        level = max(coverage(same, region), coverage_excluding(insensitive, cases[side], region))
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.lvs_spice.duplicate_insert", "Repeated SPICE insertion for this target", node)
        same.add(region)
        insensitive.add(region)
