"""The two property-evaluation scopes of DFM PROPERTY SELECT SECONDARY."""

from . import ast
from .measurement_fields import argument, head, keep_infix_line, no_extra_field, phrase
from .property_fields import layer_name, property_definition
from .name_syntax import layer_operand_key
from .tokens import TokenType as T

OP = "DFM PROPERTY SELECT SECONDARY"
OPTIONS = {"INTERSECTING", "OVERLAP", "ABUT", "SINGULAR", "EXACT", "MULTI", "NOMULTI", "NOPUSH",
           "REGION", "UNMERGED", "FULLMATCH", "PRESERVE", "GLOBALXY", "CORNER", "NODAL"}
HEADS = OPTIONS | {"SELECT", "ABSOLUTE"}
_OVERLAP_ONLY = {"ABUT ALSO", "SINGULAR", "EXACT", "MULTI", "NOMULTI", "NOPUSH", "REGION", "UNMERGED", "FULLMATCH"}


def _wrapped_statement(p, i):
    return i != p.pos and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)


def select_secondary(p, loc):
    layers, clauses = [], []
    while True:
        i = p._next_non_newline_index()
        if head(p, i, HEADS) or p.tokens[i].raw == "[":
            break
        if (p.tokens[i].type not in {T.IDENT, T.STRING, T.NUMBER} and p.tokens[i].raw not in {"(", "$"}
                or p._field_definition(i) or _wrapped_statement(p, i)):
            break
        layers.append(argument(p, HEADS, OP, "an input layer", layer=True))
    if not layers:
        p._field_error(OP + " requires an input layer")
    while head(p, i := p._next_non_newline_index(), OPTIONS):
        key = p.tokens[i].value
        p.pos = i+1
        if key == "ABUT":
            phrase(p, ("ALSO",), key)
            key = "ABUT ALSO"
        clauses.append(p._finish_node(ast.GeometryOption(key, []), i))
    while p.tokens[i := p._next_non_newline_index()].raw == "[":
        p.pos = i
        clauses.append(property_definition(p, HEADS))
    select = p._next_non_newline_index()
    if not p._take_field_token(T.IDENT, "SELECT"):
        p._field_error(OP + " requires a SELECT clause")
    i = p._next_non_newline_index()
    keep_infix_line(p, i, "SELECT", "an input layer name")
    if (p.tokens[i].type not in {T.IDENT, T.STRING, T.NUMBER} or head(p, i, HEADS)
            or p._field_definition(i) or _wrapped_statement(p, i)):
        p._field_error("SELECT requires an input layer name", i)
    p.pos = i
    target = layer_name(p)
    i = p._next_non_newline_index()
    nomulti = head(p, i, {"NOMULTI"}) and not keep_infix_line(p, i, OP)
    if nomulti:
        p.pos = i+1
    properties = []
    while p.tokens[i := p._next_non_newline_index()].raw == "[":
        p.pos = i
        properties.append(property_definition(p, HEADS))
    clauses.append(p._finish_node(ast.DfmSelectClause(target, nomulti, properties), select))
    if head(p, i, HEADS) and not keep_infix_line(p, i, OP):
        p._field_error("Unexpected or repeated DFM selection clause or option", i)
    no_extra_field(p, OP)
    return ast.DRCOp(OP, layers, [], clauses, **loc)


def validate_select(v, node, scope):
    layers, clauses = node.operands, node.modifiers
    select = next((c for c in clauses if isinstance(c, ast.DfmSelectClause)), None)
    if not layers or select is None:
        v.error("semantic.select.incomplete", "Expected an input layer and a SELECT clause", node)
        return
    derived = isinstance(select.target, ast.DfmLayerDerivation)
    base = select.target.layer if derived else select.target
    target = layer_operand_key(base)
    inputs = [layer_operand_key(layer) for layer in layers]
    formal = bool(scope.macro_owner and target and target[1] in scope.macro_owner.params)
    if target is not None:
        if target == inputs[0] and not derived:
            v.error("semantic.select.derivation", "Selecting the primary layer requires a derivation", base)
        elif not formal and all(k is not None for k in inputs) and target not in inputs:
            v.error("semantic.select.target", "SELECT must name an input layer", base)
    options = [c for c in clauses if isinstance(c, ast.GeometryOption)]
    keys = {c.kind for c in options}
    seen = set()
    single = len(layers) == 1
    for option in options:
        k = option.kind
        problem = None
        if k in seen:
            problem = "Repeated clustering option"
        elif k == "NODAL":
            problem = "NODAL is not supported by this operation"
        elif k == "PRESERVE" and (single or derived):
            problem = "PRESERVE requires multiple layers and selection without derivation"
        elif single and k not in {"UNMERGED", "GLOBALXY", "CORNER"}:
            problem = "Invalid single-layer clustering option"
        elif not single and k == "CORNER":
            problem = "CORNER requires a single input layer"
        elif not single and k in _OVERLAP_ONLY and "OVERLAP" not in keys:
            problem = "This clustering option requires OVERLAP"
        elif k == "SINGULAR" and "ABUT ALSO" not in keys:
            problem = "SINGULAR requires ABUT ALSO"
        elif ((k in {"OVERLAP", "INTERSECTING"} and seen & {"OVERLAP", "INTERSECTING"})
              or (k in {"MULTI", "NOMULTI"} and seen & {"MULTI", "NOMULTI"})
              or (k == "REGION" and seen & {"EXACT", "FULLMATCH"})
              or (k in {"EXACT", "FULLMATCH"} and "REGION" in seen)):
            problem = "Incompatible clustering options"
        if problem:
            v.error("semantic.select.option", problem, option)
        seen.add(k)
    v._validate_value(layers, scope, "layer")
    v._validate_value(clauses, scope)
