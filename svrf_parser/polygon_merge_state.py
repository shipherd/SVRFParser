"""Source-ordered polygon facts: merge state and possible property-layer origins."""

from functools import reduce
from operator import or_

from . import ast, layout_preservation
from .operation_schema import POLYGON_CONTRACTS
from .scalar_values import remember_fact, scoped_lookup


def state(expr, lookup):
    while True:
        if isinstance(expr,ast.UnaryOp) and expr.op == "COPY":
            expr = expr.operand
        elif isinstance(expr,ast.DRCOp) and expr.op in POLYGON_CONTRACTS and expr.op != "HOLES":
            expr = expr.operands[0]
        else:
            break
    if isinstance(expr,(ast.LayerRef,ast.StringLiteral)):
        return lookup(expr)
    if isinstance(expr,ast.NumberLiteral) and type(expr.value) is int and 0 <= expr.value <= 1048575:
        return "merged"
    op = getattr(expr,"op",None)
    if op in {"DFM TEXT","DFM READ"}:
        return "unmerged"
    if op == "DFM EXPAND EDGE":
        return "unmerged" if any(f.kind == "UNMERGED" for f in expr.modifiers) else "merged"
    if op in {"DFM MERGE","DFM PROPERTY MERGE","OR","EXTENTS","HOLES","EXPAND TEXT"}:
        return "merged"
    if op == "DFM COPY":
        for f in expr.modifiers:
            if f.kind == "UNMERGED":
                return "unmerged"
            if f.kind == "REGION":
                return "unmerged" if any(c.kind == "UNMERGED" for c in f.arguments) else "merged"
    return None


def _lookup(v, scope, field, combine=None):
    return scoped_lookup(v.polygon_facts, scope, v.symbol_table.guards,
                         resolve=lambda fact, _r, _q: fact[field] if fact else None, combine=combine)


def lookup_for(v, scope):
    return _lookup(v,scope,0)


def remember_terminals(v, scope, names):
    contexts = v.expression_contexts
    if contexts and (contexts.has_property_merge or contexts.has_virtual_property_layer or contexts.has_dfm_copy or v.preservation):
        for name in names:
            remember_fact(v.polygon_facts,name.upper(),None,scope,v.symbol_table.guards)


PHYSICAL, SINGLETON, INDEXED = 1, 2, 4


def origin_lookup(v, scope):
    return _lookup(v,scope,1,combine=lambda values: reduce(or_,values))


def copy_facets(v, scope):
    merge, origins, sources = lookup_for(v,scope), origin_lookup(v,scope), _lookup(v,scope,2)
    region = v.symbol_table.guards.resolve(scope.branch_path)
    def facts(layer, multiple):
        src = layout_preservation.source(layer, sources)
        keep = frozenset() if src == "" else v.preservation.kind(src,region) if v.preservation and src else None
        origin = property_origin(layer, origins) if multiple and v.expression_contexts.has_virtual_property_layer else None
        return keep, state(layer,merge) == "unmerged", bool(origin and not origin & PHYSICAL)
    return facts


def preserving_kind(v, scope, layer):
    src = layout_preservation.source(layer,_lookup(v,scope,2))
    return v.preservation.kind(src,v.symbol_table.guards.resolve(scope.branch_path)) if src else None


def property_origin(expr, lookup):
    if isinstance(expr, (ast.LayerRef, ast.StringLiteral)):
        return lookup(expr)
    if isinstance(expr, ast.NumberLiteral) and type(expr.value) is int and 0 <= expr.value <= 1048575:
        return PHYSICAL
    op = getattr(expr, "op", None)
    if op == "DFM PROPERTY NET":
        return INDEXED
    if op == "DFM PROPERTY SINGLETON":
        return SINGLETON
    if op in {"RECTANGLES", "DFM DIRECTION", "OFFGRID", "OFFGRID DIRECTIONAL"}:
        return PHYSICAL
    return None


def remember(v, node, scope):
    contexts = v.expression_contexts
    if not contexts or not (contexts.has_property_merge or contexts.has_virtual_property_layer or contexts.has_dfm_copy or v.preservation):
        return
    name, expr = node.name.upper(), getattr(node,"expression",None)
    if isinstance(node, ast.LayerDef):
        facts = ("merged", PHYSICAL, name if v.preservation else None)
    else:
        facts = (state(expr,lookup_for(v,scope)) if contexts.has_property_merge or contexts.has_dfm_copy else None,
                 property_origin(expr,origin_lookup(v,scope)) if contexts.has_virtual_property_layer else None,
                 layout_preservation.source(expr,_lookup(v,scope,2)) if contexts.has_dfm_copy or v.preservation else None)
    remember_fact(v.polygon_facts,name,facts,scope,v.symbol_table.guards)
