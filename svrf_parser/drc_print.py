"""Layer lists for the three DRC print measurements."""

from . import ast
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .offgrid import layer_type
from .rule_groups import closed_string
from .numeric_expression import valid_layer_literal
from .tokens import TokenType as T


HEADS = {("DRC", "PRINT", measure) for measure in ("AREA", "EXTENT", "PERIMETER")}


def _bare_path(p, i):
    return (p.tokens[i].type == T.IDENT and p.tokens[i+1].raw == "/"
            and p.tokens[i].end_offset == p.tokens[i+1].offset)


def _statement(p, i):
    if p._field_definition(i):
        return True
    if p.tokens[i].type != T.IDENT or p.tokens[p._next_non_newline_index(i+1)].raw in {":", "::"}:
        return False
    # MASK can name a layer unless it starts MASK SVDB DIRECTORY.
    if p.tokens[i].value == "MASK":
        return match_tokens(p.tokens, i) is not None
    return p._field_starts_statement(i)


def _postfix(p, op):
    if p.tokens[op].type != T.IDENT or _bare_path(p, op) or p._field_definition(op):
        return False
    config = p._segmenter.config
    word = p.tokens[op].value
    arg = p._next_non_newline_index(op+1)
    if p.tokens[arg].raw in {":", "::"}:
        return False
    if word in config.measurement_ops or word == "AND":
        return p.tokens[arg].raw in config.comparison_symbols
    if word == "SIZE":
        return head(p, arg, {"BY"})
    if word == "WITH" and head(p, arg, {"WIDTH"}):
        return p.tokens[p._next_non_newline_index(arg+1)].raw in config.comparison_symbols
    if word == "COPY":
        seg = p._segmenter
        return (not seg.can_start_expression_token(p.tokens[arg]) or p._field_definition(arg)
                or arg > op+1 and (seg.starts_line_statement_at(arg) or seg.starts_operation_at(arg)))
    if word == "NET" and p.tokens[arg].type == T.STRING:
        end = p._next_non_newline_index(arg+1)
        return (p.tokens[end].type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}
                or p.tokens[end].raw == "}" or _statement(p, end))
    return False


def _field_end(p, i):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return None
    if t.raw == "(":
        end = atom_end(p, i)
        if end is not None and (head(p, end, p._segmenter.config.infix_words) or _postfix(p, end)):
            return None
    if t.type not in NAME_PART_TYPES:
        return i
    if _bare_path(p, i):
        return i+1  # Diagnose the slash, not a keyword in the path.
    end = i + 1
    while p.tokens[sep := p._next_non_newline_index(end)].raw in {":", "::"}:
        part = p._next_non_newline_index(sep+1)
        if p.tokens[part].type not in NAME_PART_TYPES:
            return sep
        # A wrapped qualifier must not borrow a new statement's first word.
        if (p.tokens[sep].end_offset != p.tokens[part].offset
                and (part != sep+1 or p.tokens[end-1].end_offset == p.tokens[sep].offset)):
            op = atom_end(p, part)
            if _statement(p, part) or next_field_infix(p, part) or op is not None and _postfix(p, op):
                return sep
        end = part+1
    if _statement(p, i) or _postfix(p, end):
        return None
    if next_field_infix(p, i):
        # Count operands after the whole head: INSIDE EDGE A B vs. A INSIDE EDGE B.
        hit = match_tokens(p.tokens, end)
        if not hit and not p._field_starts_statement(end):
            return None
        left = p._next_non_newline_index(hit[1] if hit else end+1)
        if _statement(p, left):
            return None
        right = atom_end(p, left)
        if (right is not None and p.tokens[end].value == "AND"
                and p.tokens[p._next_non_newline_index(right)].raw in p._segmenter.config.comparison_symbols):
            return end  # A count constraint takes just one input after AND.
        if (right is None or not p._segmenter.can_start_expression_token(p.tokens[right]) or _statement(p, right)
                or p.tokens[end].value == "AND" and head(p, right, {"CONNECTED", "LVSCAREFUL"})):
            return None
    return end


def _issue(p, i, message):
    end = i
    while (tail := _field_end(p, end)) is not None:
        if p.tokens[end].raw == "[":
            tail = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            tail = atom_end(p, end) or end+1
        elif p.tokens[end].raw in {"/", ".", "$", "~"}:
            tail = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(max(end+1, tail))
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    while True:
        i = p._next_non_newline_index()
        end = _field_end(p, i)
        if end is None:
            break
        if end == i:
            _issue(p, i, "Expected a layer in " + " ".join(words))
        if p.tokens[end].raw in {":", "::"}:
            _issue(p, end, "Incomplete qualified layer name")
        for j in range(i, end):
            if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
                _issue(p, j, "Unterminated quoted layer name")
        t = p.tokens[i]
        if end == i+1 and t.type == T.NUMBER:
            layer = ast.NumberLiteral(t.value)
        elif end == i+1 and t.type == T.STRING:
            layer = ast.StringLiteral(t.value)
        else:
            name = name_from_span(p.tokens, i, end)
            layer = ast.LayerRef(spelled_name(p.tokens, i, end, name))
        p.pos = end
        args.append(p._finish_node(layer, i))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for layer in node.arguments:
        yield "layer", layer


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a layer in " + " ".join(node.keywords), node)
    area = node.keywords[-1] == "AREA"
    for layer in node.arguments:
        if isinstance(layer, ast.NumberLiteral):
            kind = "original" if valid_layer_literal(layer) else "invalid"
        else:
            name = layer.name if isinstance(layer, ast.LayerRef) else layer.value
            if not name:
                v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", layer)
                continue
            v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
            kind = layer_type(v, scope, layer)
        if kind in {"error", "invalid"} or area and kind == "edge":
            message = "Expected a polygon layer" if area else "Expected a polygon or edge layer"
            v.error("semantic.drc_print.layer_kind", message, layer)
