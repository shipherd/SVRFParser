"""Rule-check selection: names, original layers, and product-specific flags."""

from . import ast, rule_groups
from .command_dictionary import CHECK_SELECTIONS, match_tokens
from .exceptions import ParseError
from .semantic_original_layers import require_original
from .tokens import TokenType as T

HEADS = frozenset(tuple(s.split()) for s in CHECK_SELECTIONS)


def flag(seg, head, i):
    if head not in ("ERC SELECT CHECK", "DFM SELECT CHECK"):
        return None
    def word(j, expected):
        t = seg._token_at(j)
        if (t.type != T.IDENT or t.raw.upper() != expected or
                rule_groups.field_end(seg.tokens, j, seg.length) != j + 1):
            return False
        # The second word of an option can instead name the next rule or layer.
        return not (seg.starts_assignment_at(j) or seg.starts_rule_check_at(j, "top"))
    if head == "DFM SELECT CHECK":
        return ("NODAL", i+1) if word(i, "NODAL") else None
    j = seg.next_non_newline_index(i+1)
    if word(i, "SVDB"):
        return ("SVDB ONLY", j+1) if word(j, "ONLY") else ("SVDB", i+1)
    if word(i, "ABORT") and word(j, "LVS") and not match_tokens(seg.tokens, j):
        return "ABORT LVS", j+1
    return None


def extent(seg, head, end):
    return rule_groups.extent(seg, end, lambda i: flag(seg, head, i))


def is_layer(head, index):
    return head[-1] == "LAYER" or head[-1] == "EMPTY" and index == 0


def parse(p, words, end):
    start = p._cur()
    name = " ".join(words)
    limit = extent(p._segmenter, name, end)
    args = []
    pos = end
    while (i := p._next_non_newline_index(pos)) < limit:
        t = p.tokens[i]
        if option := flag(p._segmenter, name, i):
            kind, pos = option
            f = ast.GeometryOption(kind, [])
        else:
            pos = rule_groups.field_end(p.tokens, i, limit)
            for tok in p.tokens[i:pos]:
                if tok.type == T.STRING and not rule_groups.closed_string(tok.raw):
                    raise ParseError("Unterminated quoted selection name", tok.line, tok.col, tok,
                                     recovery_end=pos, recovery_limit=limit)
            value = "".join(tok.value if tok.type == T.STRING else tok.raw for tok in p.tokens[i:pos])
            if is_layer(words, len(args)) and not (t.type == T.STRING and pos == i+1):
                if t.type == T.NUMBER and pos == i+1:
                    f = ast.NumberLiteral(t.value)
                elif t.raw in ("+", "-") and pos == i+2 and p.tokens[i+1].type == T.NUMBER:
                    f = ast.NumberLiteral(p.tokens[i+1].value * (-1 if t.raw == "-" else 1))
                else:
                    f = ast.LayerRef(value.upper())
            else:
                f = ast.StringLiteral(value)
        args.append(p._finish_node(f, i, pos))
    p.pos = pos
    return ast.Directive(keywords=words, arguments=args, **p._loc(start))


def validate(v, node, scope):
    names = 0
    stage = 0
    for i, f in enumerate(node.arguments):
        if isinstance(f, ast.GeometryOption):
            order = 2 if f.kind.startswith("SVDB") else 1
            if names or order <= stage:
                v.error("semantic.rule_selection.option_order", "Selection options must precede the names in the documented order", f)
            if node.keywords[0] == "ERC" and (f.line != node.line or f.end_line != node.line):
                v.error("semantic.rule_selection.option_line", "ERC selection options must be on the primary statement line", f)
            stage = order
        elif is_layer(node.keywords, i):
            if isinstance(f, ast.NumberLiteral):
                v.error("semantic.rule_selection.layer_name", "An original layer name, not a layer number, is required", f)
                continue
            name = f.name if isinstance(f, ast.LayerRef) else f.value
            if not name or "*" in name and (not isinstance(f, ast.StringLiteral) or node.keywords[-1] != "LAYER"):
                v.error("semantic.rule_selection.layer_name", "Expected a layer name or a permitted quoted layer pattern", f)
            elif "*" not in name:
                v._validate_value(f, scope, context="layer")
                require_original(v, f, scope, "semantic.rule_selection.original_layer", "Check selection requires an original input layer")
        else:
            names += 1
            if not f.value:
                v.error("semantic.rule_selection.empty_name", "Expected a nonempty rule or group name", f)
    if not node.arguments or not names and node.keywords[-1] != "LAYER":
        v.error("semantic.directive.missing_argument", "Expected a selection name", node)
