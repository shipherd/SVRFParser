"""DFM ANALYZE input layers, statistic, capture region and reporting clauses."""

from . import ast
from .dfm_database import annotation_field
from .layout_cell_lists import local_owner
from .property_fields import MEASUREMENTS, OPENERS, formula_calls
from .measurement_fields import argument, bounds, check_interval, head, keep_infix_line, phrase
from .name_syntax import layer_operand_key
from .numeric_expression import BELOW_ONE, integral_literal, integral_operand, unit_sides
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OP = "DFM ANALYZE"
_DIMS = {"WINDOW", "CENTERS", "NUMWIN", "OVERLAP", "STEP"}
_BY = {"ALLDEPTH", "NOHIER", "NOPSEUDO", "RESULT"}
_REPORT = {"COORD", "DV", "DX", "ONLY"}
_MAIN = _DIMS | {"ANNOTATE", "COMMENT", "INSIDE", "RDB", "BY", "BACKUP"}
_HEADS = _MAIN | _BY | _REPORT | {"CENTERED"}
_CMP = PARSER_SPEC.table("comparison_symbols")


def _word(p, i):
    if not head(p, i, _HEADS):
        return None
    k = p.tokens[i].value
    if k == "INSIDE" and not head(p, p._next_non_newline_index(i+1), {"OF"}):
        return None  # A layer operation enclosing the completed analysis.
    if i != p.pos and p._segmenter.starts_infix_line(i):
        return None
    return k


def _literal(p, kind, *, path=False):
    i = p._next_non_newline_index()
    keep_infix_line(p, i, kind, "a literal value")
    reserved = head(p, i, _HEADS) and p._compact_field_end(i, path=path) == i+1
    value = None if reserved else p._literal_field(path=path)
    if value is None:
        p._field_error(kind+" requires a literal value", i)
    return p._finish_node(ast.StringLiteral(str(value)), i)


def _number(p, kind, *, optional=False):
    return argument(p, _HEADS, kind, "a value", optional=optional, numeric=True, keep_next=True)


def _formula(p, start):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.raw in {"]", "}"} or p._field_definition(i) or t.type==T.EOF or t.type==T.PREPROCESSOR and t.value not in OPENERS:
        p._field_error("DFM ANALYZE requires a bracketed expression", i)
    p.pos = i
    value = p._parse_expression(0, stop_tokens={"]"}, stop_on_newline=False, context="dfm_property")
    if not p._take_field_token(T.SYMBOL, "]"):
        p._field_error("DFM ANALYZE expression requires ]")
    return p._finish_node(ast.AnalyzeFormula(value, bounds(p, _HEADS, OP, numeric=True, keep_next=True)), start)


def _field(p, i, key):
    args = []
    if key == "ANNOTATE":
        return annotation_field(p, i)
    if key == "COMMENT":
        args.append(_literal(p, key))
    elif key in _DIMS:
        val = _number(p, key, optional=key == "CENTERS")
        if val is not None:
            args.append(val)
            if (val := _number(p, key, optional=True)) is not None:
                args.append(val)
    elif key == "INSIDE":
        phrase(p, ("OF",), key)
        key = "INSIDE OF"
        if p._take_field_token(T.IDENT, "EXTENT"):
            key += " EXTENT"
        elif p._take_field_token(T.IDENT, "LAYER"):
            key += " LAYER"
            args.append(argument(p, _HEADS, key, "a boundary layer", layer=True, keep_next=True))
            j = p._next_non_newline_index()
            if _word(p,j) == "CENTERED":
                p.pos = j+1
                args.append(p._finish_node(ast.GeometryOption("CENTERED", [_number(p,"CENTERED")]), j))
        else:
            for _ in range(4):
                j = p._next_non_newline_index()
                if p.tokens[j].raw.startswith("-"):
                    p._field_error("Parenthesize negative boundary coordinates", j)
                args.append(_number(p, key))
    elif key in {"RDB", "BY"}:
        report = key == "RDB"
        if not report:
            phrase(p, ("CELL",), key)
            key = "BY CELL"
        while (k := _word(p, j := p._next_non_newline_index())) in (_REPORT if report else _BY):
            if report and p._compact_field_end(j, path=True) != j+1:
                break  # A filename can start with a flag followed by punctuation.
            p.pos = j+1
            values = []
            if k == "RESULT":
                phrase(p, ("CELLS",), k)
                k = "RESULT CELLS"
                values.append(_literal(p, k))
            args.append(p._finish_node(ast.GeometryOption(k, values), j))
        if report:
            args.append(_literal(p, key, path=True))
    elif key != "BACKUP":
        p._field_error(key+" requires its owning clause", i)
    return p._finish_node(ast.GeometryOption(key, args), i)


def parse(p, loc):
    layers, fields = [], []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if (_word(p,i) or t.type not in {T.IDENT,T.STRING,T.NUMBER} and t.raw not in {"(", "$"}
                or p._field_definition(i) or i != p.pos and (p._field_starts_statement(i) or p._segmenter.starts_infix_line(i))
                or layers and t.type == T.IDENT and t.value in p._segmenter.config.infix_words):
            break
        layers.append(argument(p,_HEADS,OP,"an input layer",layer=True))
    if not layers:
        p._field_error(OP+" requires an input layer", i)
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.raw == "[":
            p.pos = i+1
            fields.append(_formula(p, i))
        elif (key := _word(p,i)) is not None:
            p.pos = i+1
            fields.append(_field(p,i,key))
        elif t.type == T.SYMBOL and t.value in _CMP:
            p._field_error("A DFM ANALYZE constraint must immediately follow its bracketed expression", i)
        else:
            if (i == p.pos and not p._field_definition(i) and (t.type in {T.STRING,T.NUMBER} or t.raw in {"(","$"}
                    or t.type == T.IDENT and t.value not in p._segmenter.config.infix_words and not p._field_starts_statement(i))):
                p._field_error("Unexpected DFM ANALYZE field", i)
            break
    return ast.DRCOp(OP, layers, [], fields, **loc)


def fact_fields(op):
    yield from (("layer",x) for x in op.operands)
    for f in op.modifiers:
        if isinstance(f,ast.AnalyzeFormula):
            yield from (("scalar", c.value) for c in f.constraints)
        elif isinstance(f,ast.GeometryOption):
            if f.kind == "INSIDE OF LAYER":
                yield "layer", f.arguments[0]
                if len(f.arguments)>1:
                    yield "scalar", f.arguments[1].arguments[0]
            elif f.kind in _DIMS or f.kind == "INSIDE OF":
                yield from (("scalar", x) for x in f.arguments)


def _invalid_dimension(k, x, lookup):
    val = constant_number(x, lookup=lookup)
    if val is None:
        # A failed fold is conclusive only for an out-of-range literal.
        return not integral_literal(x)
    if k == "NUMWIN":
        return val < 1 or not val.is_integer() or not integral_operand(x, lookup)
    if k in {"WINDOW", "OVERLAP"}:
        if val == 1:
            sides = unit_sides(x, lookup)
            return sides == BELOW_ONE if k == "WINDOW" else -1 not in sides
        return val < 1 if k == "WINDOW" else val < 0 or val > 1
    return val <= 0  # STEP or CENTERS


def validate(v, op, scope):
    from .offgrid import layer_lookup
    lookup = scoped_lookup(v.scalar_values,scope,v.symbol_table.guards)
    kind = layer_lookup(v,scope)
    inputs = {layer_operand_key(x) for x in op.operands}
    referenced, seen = set(), set()
    flags = {f.kind for f in op.modifiers if isinstance(f,ast.GeometryOption)}

    def issue(code, message, site):
        v.error("semantic.analyze."+code, message, site)

    def duplicate(k, keys, site):
        if k in keys:
            issue("duplicate","Repeated analysis field",site)
        keys.add(k)

    for f in op.modifiers:
        if isinstance(f, ast.AnalyzeFormula):
            duplicate("formula",seen,f)
            check_interval(v, f.constraints, "semantic.analyze.interval", lookup)
            for name,_,n,_,_,_ in formula_calls(f.expression,scope,v.symbol_table.guards):
                if name not in MEASUREMENTS:
                    continue
                minimum, kinds = MEASUREMENTS[n.name]
                if not kinds:
                    issue("measurement","Measurement is only available in DFM Property",n)
                    continue
                if not minimum <= len(n.args) <= 1:
                    issue("measurement","Invalid number of measurement layers",n)
                    continue
                if not n.args:
                    continue
                x = n.args[0]
                ref = layer_operand_key(x)
                if ref is not None and ref in inputs:
                    referenced.add(ref)
                if not isinstance(x,(ast.LayerRef,ast.StringLiteral,ast.NumberLiteral)) or (
                        ref is not None and None not in inputs and ref not in inputs):
                    issue("measurement_layer","Measurement requires a named analysis input layer",x)
                elif (known := kind(x)) is not None and known not in kinds:
                    issue("measurement_kind","Incompatible layer kind for this measurement",x)
            continue
        if not isinstance(f,ast.GeometryOption):
            continue
        k = f.kind
        if k != "COMMENT":
            duplicate("boundary" if k.startswith("INSIDE OF") else k, seen, f)
        if (k in {"CENTERS","STEP","BACKUP"} and "WINDOW" not in flags or
                k == "OVERLAP" and "NUMWIN" not in flags):
            issue("requires","Missing parent capture option",f)
        if (k == "BY CELL" and seen & {"WINDOW","NUMWIN"} or k in {"WINDOW","NUMWIN"} and "BY CELL" in seen or
                k == "NUMWIN" and seen & {"STEP","BACKUP"} or k in {"STEP","BACKUP"} and "NUMWIN" in seen):
            issue("partition","Incompatible capture partition options",f)
        if k in {"BY CELL","RDB"}:
            local = set()
            for field in f.arguments:
                if isinstance(field,ast.GeometryOption):
                    duplicate(field.kind, local, field)
                    if field.kind == "RESULT CELLS":
                        ref = field.arguments[0]
                        if not ref.value.startswith("$") and not (scope.macro_owner and ref.value.upper() in scope.macro_owner.params):
                            v.cell_lists.use(ref,ref.value,scope.branch_path,"semantic.analyze.",namespace=local_owner(ref,scope))
        for x in f.arguments if k in _DIMS else ():
            if _invalid_dimension(k, x, lookup):
                issue("dimension","Invalid capture dimension or window count",x)
    for f in op.modifiers:
        if isinstance(f,ast.GeometryOption) and f.kind == "INSIDE OF LAYER":
            x = f.arguments[0]
            if kind(x) in {"edge","error"}:
                issue("boundary_layer","The capture boundary requires a polygon layer",x)
            if layer_operand_key(x) in referenced:
                issue("boundary_input","A measured input cannot also be the boundary layer",x)
            if len(f.arguments) > 1:
                size = f.arguments[1].arguments[0]
                val = constant_number(size,lookup=lookup)
                if val is not None and val <= 0:
                    issue("dimension","Expected a positive centered boundary size",size)
