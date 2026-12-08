"""Hierarchy PUSH: one source layer, a LOCATE target and optional flags."""

from . import ast
from .measurement_fields import argument, atom_end, head, keep_infix_line, resume_before_field
from .offgrid import layer_lookup
from .tokens import TokenType as T

FIELDS = {"LIGHT", "MEDIUM", "LOCATE", "NOHCELLS"}
WORDS = FIELDS | {"PUSH"}


def _after_field(p, i):
    if p.tokens[i].value != "LOCATE":
        return i+1
    j = p._next_non_newline_index(i+1)
    if head(p, j, WORDS) or p._field_definition(j):
        return None
    return atom_end(p, j)


def _can_finish_left(p, primary):
    # A following input instead starts a fresh prefix PUSH. Look through
    # complete options only; do not claim the next statement or PUSH CELL.
    j = primary + 1
    i = p._next_non_newline_index(j)
    if head(p, i, {"CELL"}):
        return False
    while head(p, i, FIELDS):
        j = _after_field(p, i)
        if j is None:
            return True  # Let the field parser diagnose the missing target.
        i = p._next_non_newline_index(j)
    t = p.tokens[i]
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or p._field_definition(i)
            or t.type == T.SYMBOL and t.raw not in {"(", "$"}
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and
            (t.value in p._segmenter.config.infix_words or i != j and p._field_starts_statement(i)))


def primary_at(p, start, *, left=False):
    """Recognize reordered elements without parsing unrelated statements on a probe."""
    i, have_layer = start, left
    while True:
        if head(p, i, {"PUSH"}):
            if not have_layer or _can_finish_left(p, i):
                return i
            return None
        if head(p, i, FIELDS):
            end = _after_field(p, i)
        elif not have_layer and not p._field_definition(i):
            end = atom_end(p, i)
            have_layer = True
        else:
            return None
        if end is None:
            return None
        i = p._next_non_newline_index(end)


def _target(p):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.NUMBER, T.STRING}:
        return argument(p, WORDS, "PUSH LOCATE", "a target layer", layer=True, keep_next=True)
    keep_infix_line(p, i, "PUSH LOCATE", "a target layer")
    end = p._segmenter.scan_name_end(i)
    single = end == p._next_non_newline_index(i+1)
    if (end is None or head(p, i, WORDS) or p._field_definition(i) or
            i != p.pos and t.type == T.IDENT and single and p._field_starts_statement(i)
            and p.tokens[i+1].type in {T.IDENT,T.NUMBER,T.STRING} and not head(p,i+1,WORDS)
            and not p._field_definition(i+1) and p.tokens[i+1].value not in p._segmenter.config.infix_words):
        p._field_error("PUSH LOCATE requires a target layer", i)
    p.pos = i
    if single and t.type in {T.NUMBER,T.STRING}:
        p.pos = i+1
        value = ast.NumberLiteral(t.value) if t.type == T.NUMBER else ast.StringLiteral(t.value)
    else:
        value = ast.LayerRef(p._parse_name())
    return p._finish_node(value, i)


def parse(p, primary, left=None):
    loc = p._loc(p.tokens[primary])
    fields, sites, seen = [], [], set()
    while True:
        i = p._next_non_newline_index()
        if i == primary:
            p.pos = i+1
            continue
        if head(p, i, FIELDS) and not (i > primary and left is not None and i != p.pos
                                       and p._segmenter.starts_infix_line(i)):
            key = p.tokens[i].value
            group = "mode" if key in {"LIGHT", "MEDIUM"} else key
            if group in seen:
                p._field_error("Repeated or conflicting PUSH option: "+key, i)
            seen.add(group)
            p.pos = i+1
            if key == "LOCATE":
                layer = _target(p)
                field = p._finish_node(ast.GeometryOption(key, [layer]), i)
                sites.append(field)
                fields.append(field)
            else:
                fields.append(key)
                sites.append(p._finish_node(ast.AstNode(), i))
        elif left is None:
            resume_before_field(p, 1, WORDS)
            left = argument(p, FIELDS, "PUSH", "an input layer", layer=True, keep_next=True)
        else:
            break
    if not fields:
        return ast.UnaryOp("PUSH", left, **loc)
    result = ast.DRCOp("PUSH", [left], [], fields, **loc)
    result._modifier_sites = tuple(sites)
    return result


def validate_input(v, layer, scope):
    if layer_lookup(v, scope)(layer) in {"edge", "error"}:
        v.error("semantic.push.layer_kind", "PUSH requires an original or derived polygon layer", layer)
