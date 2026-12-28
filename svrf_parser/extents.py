"""Per-polygon EXTENTS, distinct from EXTENT and the MEASURE EXTENTS option."""

from . import ast
from .command_dictionary import match_tokens
from .measurement_fields import argument, atom_end, head, no_extra_field, phrase, resume_before_field, scalar_end
from .offgrid import layer_lookup
from .numeric_expression import valid_layer_literal
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

PRIMARY = {"EXTENTS"}
FIELDS = {"CENTERS", "SQUARES", "INSIDE"}
WORDS = PRIMARY | FIELDS
_P, _L, _F = 1, 2, 4


def _mode(p, i):
    if head(p, i, FIELDS):
        k = p.tokens[i].value
        if k != "INSIDE" or head(p, p._next_non_newline_index(i+1), {"OF"}):
            return k
    return None


def _reserved(p, i):
    return head(p, i, PRIMARY) or _mode(p, i)


def _layer_end(p, i):
    if not _reserved(p, i) and not p._field_definition(i):
        return atom_end(p, i)
    return None


def _ends(p, i, mode):
    if mode == "INSIDE":
        of = p._next_non_newline_index(i+1)
        j = p._next_non_newline_index(of+1)
        if head(p, j, {"LAYER"}):
            end = _layer_end(p, p._next_non_newline_index(j+1))
            if end is not None:
                yield end
    else:
        yield i+1
        if mode == "CENTERS":
            end = scalar_end(p, p._next_non_newline_index(i+1), _reserved)
            if end is not None:
                yield end


def _row(p, i, seen=0):
    """Recognize an entire independent row, not just a prefix shared by two rows."""
    t = p.tokens[i]
    if t.type in {T.NEWLINE, T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {")", "}"}:
        return (seen & (_P | _L)) == (_P | _L)
    if head(p, i, PRIMARY):
        return not seen & _P and _row(p, i+1, seen | _P)
    mode = _mode(p, i)
    if mode:
        return not seen & _F and any(p.tokens[e-1].line == t.line and _row(p, e, seen | _F)
                                     for e in _ends(p, i, mode))
    end = None if seen & _L else _layer_end(p, i)
    return end is not None and p.tokens[end-1].line == t.line and _row(p, end, seen | _L)


def _command(p, i):
    # A word such as MASK starts some specifications but is not by itself a command.
    return p._field_starts_statement(i) and (p._segmenter.starts_operation_at(i) or match_tokens(p.tokens, i) is not None)


def _available(p, end):
    i = p._next_non_newline_index(end)
    return (_layer_end(p, i) is not None and
            not (p.tokens[i].type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and
                 p.tokens[i].value in p._segmenter.config.infix_words) and
            not (i != end and (_command(p, i) or p._segmenter.starts_infix_line(i) or _row(p, i))))


def separate_row(p, i):
    return i > 0 and p.tokens[i-1].type == T.NEWLINE and _row(p, i)


def primary_at(p, start, *, left=False):
    if left and separate_row(p, start):
        return None
    if head(p, start, PRIMARY):
        return None if left and _available(p, start+1) else start
    mode = _mode(p, start)
    if mode:
        for end in _ends(p, start, mode):
            i = p._next_non_newline_index(end)
            if head(p, i, PRIMARY):
                if not left or not _available(p, i+1):
                    return i
            elif not left:
                layer = _layer_end(p, i)
                if layer is not None:
                    j = p._next_non_newline_index(layer)
                    if head(p, j, PRIMARY) and not _available(p, j+1):
                        return j
    return None


def _with_size(p, after_field, primary, layer):
    i = p._next_non_newline_index(after_field)
    if i > primary and i != after_field and _row(p, i):
        return False
    if layer is not None:
        return True
    # When CENTERS precedes the sole input, do not spend that input on
    # its optional size. A separate layer may follow the primary instead.
    end = scalar_end(p, i, _reserved)
    if end is None:
        return False
    following = p._next_non_newline_index(end)
    if following < primary:
        layer_end = _layer_end(p, following)
        if layer_end is not None and p._next_non_newline_index(layer_end) == primary:
            return True
    return _available(p, primary+1 if following == primary else end)


def _arg(p, primary, op, label, *, scalar=False):
    i = p._next_non_newline_index()
    before = i < primary and not _reserved(p, i) and not p._field_definition(i)
    if i != p.pos:
        end = _layer_end(p, i) if not scalar else None
        own_mode = end is not None and _mode(p, p._next_non_newline_index(end)) and not _row(p, i)
        if before or own_mode or (p.tokens[i].type == T.IDENT and not _command(p, i)
                                  and not p._segmenter.starts_infix_line(i) and not p._field_definition(i)):
            p.pos = i
    return argument(p, WORDS, op, label, layer=not scalar, optional=scalar and not before, keep_next=True)


def parse(p, primary, layer=None):
    p.pos = min(p.pos, primary)
    fields = []
    while True:
        i = p._next_non_newline_index()
        if i == primary:
            p.pos = i+1
            continue
        mode = _mode(p, i)
        if mode and i > primary and layer is not None and separate_row(p, i):
            break
        if mode:
            if fields:
                p._field_error("EXTENTS accepts only one output mode", i)
            p.pos = i+1
            args = []
            if mode == "INSIDE":
                mode = "INSIDE OF LAYER"
                phrase(p, ("OF", "LAYER"), mode)
                args.append(_arg(p, primary, mode, "a restriction layer"))
            elif mode == "CENTERS" and _with_size(p, p.pos, primary, layer):
                size = _arg(p, primary, "CENTERS", "a size", scalar=True)
                if size is not None:
                    args.append(size)
            fields.append(p._finish_node(ast.GeometryOption(mode, args), i))
        elif layer is None:
            resume_before_field(p, 1, WORDS)
            layer = _arg(p, primary, "EXTENTS", "an input layer")
        else:
            break
    return ast.DRCOp("EXTENTS", [layer], [], fields, **p._loc(p.tokens[primary]))


def check_tail(p):
    no_extra_field(p, "EXTENTS")
    i, t = p.pos, p.tokens[p.pos]
    if (t.type == T.IDENT and i and p.tokens[i-1].type != T.NEWLINE and not p._field_definition(i)
            and (p.tokens[i+1].type in {T.NEWLINE, T.EOF} or p.tokens[i+1].raw in {")", "}"})
            and t.value not in p._segmenter.config.infix_words and not p._segmenter.starts_operation_at(i)
            and match_tokens(p.tokens, i) is None):
        p._field_error("Unexpected extra value after EXTENTS", i)


def fact_fields(node):
    for layer in node.operands:
        yield "layer", layer
    for field in node.modifiers:
        for value in field.arguments:
            yield ("layer" if field.kind == "INSIDE OF LAYER" else "scalar"), value


def validate(v, node, scope):
    lookup = layer_lookup(v, scope)
    for role, layer in fact_fields(node):
        if role != "layer":
            constant_number(layer, lookup=scoped_lookup(v.scalar_values, scope, v.symbol_table.guards),
                            quoted_refs=True, on_error=v.error)
            continue
        if isinstance(layer, ast.NumberLiteral) and not valid_layer_literal(layer):
            v.error("semantic.extents.layer_number", "Original layer number must be an integer from 0 to 1048575", layer)
        elif lookup(layer) in {"edge", "error"}:
            v.error("semantic.extents.layer_kind", "EXTENTS requires an original or derived polygon layer", layer)
