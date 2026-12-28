"""Layout cell-list and routing-layer selectors for PERC LDL reduction."""

from . import ast, layer_fields
from .exceptions import ParseError
from .layout_cell_lists import local_owner, name_value, valid_name
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .pex_net_selectors import _name_end as _selector_end
from .rule_groups import closed_string
from .semantic_original_layers import validate_original_operand
from .tokens import TokenType as T


_PREFIX = ("PERC", "LDL", "LAYOUT", "REDUCE")
CELL_LIST = (*_PREFIX, "CELL", "LIST")
TOP_LAYERS = (*_PREFIX, "TOP", "LAYERS")
HEADS = {CELL_LIST, TOP_LAYERS}


def _name_end(p, i):
    end = i + 1
    while p.tokens[end].raw in {":", "::"} and p.tokens[end+1].type in NAME_PART_TYPES:
        end += 2
    return end


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _issue(p, i, message, *, after=None):
    # A rejected selector cannot become the left input of the next operation.
    # The pad parser calls this without claiming a reduction field.
    if after is None:
        end, boundary, name_end = i, _boundary, _name_end
    else:
        end, boundary, name_end = p._next_non_newline_index(after), layer_fields.boundary, _selector_end
    while not boundary(p, end):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif after is not None and p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = name_end(p, end)
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _operand(p, i, end, cells):
    t = p.tokens[i]
    if not cells and t.type == T.NUMBER:
        if end != i + 1 or not t.raw.isdecimal():
            _issue(p, i, "Expected an integer routing layer number", after=end)
        value = ast.NumberLiteral(t.value)
    elif t.type == T.STRING and end == i + 1:
        value = ast.StringLiteral(t.value)
    elif cells:
        end = p._compact_field_end(i)
        if any(token.raw in {"*", "/"} for token in p.tokens[i:end]):
            _issue(p, i, "Expected a list name, not a cell pattern", after=end)
        value = ast.LayerRef("".join(token.raw for token in p.tokens[i:end]))
    else:
        name = name_from_span(p.tokens, i, end)
        value = ast.LayerRef(spelled_name(p.tokens, i, end, name))
    p.pos = end
    return p._finish_node(value, i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    if p._field_definition(end-1):
        _issue(p, end-1, "Incomplete PERC LDL LAYOUT REDUCE statement")
    p.pos = end
    cells = tuple(words) == CELL_LIST
    args = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        wrap = not cells and t.type in {T.IDENT, T.STRING}
        end = _selector_end(p, i, wrap) if t.type in NAME_PART_TYPES else i
        if end != i and p.tokens[end].raw in {":", "::"}:
            _issue(p, end, "Expected a qualified name", after=end+1)
        # Ignore a keyword before a wrapped qualifier. Use the final component
        # to distinguish a following prefix operation from an infix expression.
        if end > i+1 and p.tokens[i+1].type == T.NEWLINE:
            if p._field_definition(i) or (next_field_infix(p, i) and layer_fields.boundary(p, end-1)):
                break
        elif layer_fields.boundary(p, i):
            break
        if end == i or cells and args:
            _issue(p, i, "Unexpected field in " + " ".join(words), after=end)
        for j in range(i, end):
            part = p.tokens[j]
            if part.type == T.STRING and not closed_string(part.raw):
                _issue(p, j, "Unterminated name", after=end)
            if not cells and part.type == T.IDENT and part.raw.endswith("?"):
                _issue(p, j, "Quote wildcard names", after=end)
        args.append(_operand(p, i, end, cells))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    role = "literal" if tuple(node.keywords) == CELL_LIST else "layer"
    for arg in node.arguments:
        yield role, arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an argument for " + " ".join(node.keywords), node)
        return
    if tuple(node.keywords) == CELL_LIST:
        site, = node.arguments
        name, namespace = name_value(site), local_owner(site, scope)
        if namespace is None and not valid_name(name):
            v.error("semantic.cell_list.list_name", "Invalid layout cell list name", site)
        elif not (scope.macro_owner and name.upper() in scope.macro_owner.params):
            v.cell_lists.use(site, name, scope.branch_path, "semantic.cell_list.", namespace=namespace)
        return
    for layer in node.arguments:
        if isinstance(layer, ast.NumberLiteral):
            validate_original_operand(v, layer, scope, " ".join(TOP_LAYERS), "semantic.perc_ldl_reduce.")
            continue
        name = name_value(layer)
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", layer)
        else:
            v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
