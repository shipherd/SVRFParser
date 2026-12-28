"""Driver endpoint tags for inductance extraction."""

from . import ast
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .measurement_fields import head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .pex_inductance_mode import MODE
from .pex_net_selectors import _boundary, _name_end
from .preprocessor_guards import configuration_rows, coverage
from .tokens import TokenType as T


HEADS = {("PEX", "GENERATE", "DRIVER", "FILE", "TAG")}
_TAGS = {"D", "DRAIN", "S", "SOURCE", "T", "TEXT PORT", "C", "COLLECTOR", "E", "EMITTER", "NEG", "POS"}


def _tag_end(p, i):
    # SOURCE and PORT only start commands with a matching second keyword.
    if head(p, i, {"SOURCE", "PORT", "TEXT"}) and not next_field_infix(p, i):
        j = p._next_non_newline_index(i+1)
        if p.tokens[i].value == "TEXT":
            if head(p, j, {"PORT"}) and not next_field_infix(p, j):
                return j+1
            if (p.tokens[j].type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}
                    or p.tokens[j].raw == "}" or p._field_definition(j)):
                return i+1
            # A lone TEXT among tags is not a coordinate-bearing TEXT statement.
            if head(p, j, _TAGS):
                k = p._next_non_newline_index(j+1)
                if head(p, k, _TAGS) or _boundary(p, k) or match_tokens(p.tokens, j):
                    return i+1
        elif match_tokens(p.tokens, i) is None:
            return i+1
    if _boundary(p, i):
        return None
    if p.tokens[i].type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}:
        return i+1
    return i


def _bad_tag(p, i):
    end = i
    while (after := _tag_end(p, end)) is not None:
        if after > end:
            end = after
        elif p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end)
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError("Expected a driver tag", t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    tags = []
    while True:
        i = p._next_non_newline_index()
        end = _tag_end(p, i)
        if end is None:
            break
        if end == i:
            _bad_tag(p, i)
        p.pos = end
        name = p.tokens[i].raw
        if end > i+1:
            name += " " + p.tokens[end-1].raw
        tags.append(p._finish_node(ast.TraceName(name), i))
    return ast.Directive(words, tags, **p._loc(start))


def fields(node):
    for tag in node.arguments:
        yield "literal", tag


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected at least one driver tag", node)
    for tag in node.arguments:
        if ascii_name_key(tag.name) not in _TAGS:
            v.error("semantic.directive.invalid_value", "Unknown driver tag", tag)


def finish(v, statements):
    peec, possible, requests = set(), set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words = tuple(node.keywords)
        if words == MODE and node.arguments[0].kind == "PEEC":
            (peec if certain else possible).add(region)
        elif words in HEADS:
            requests.append((node, region, certain))
    for node, region, certain in requests:
        level = coverage(peec, region)
        if level or coverage(possible, region):
            report = v.error if certain and level == 2 else v.warning
            report("semantic.pex.driver_tags_peec", "Driver tags are not supported in PEEC mode", node)
