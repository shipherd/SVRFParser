"""DFM PROPERTY input layers, clustering options and per-property predicates."""

from . import ast, polygon_merge_state
from .measurement_fields import check_interval, head, keep_infix_line, no_extra_field, phrase, window_coordinates
from .name_syntax import layer_operand_key
from .property_fields import LABEL_INDEX, LAYER_FUNCTIONS, MEASUREMENTS, PROPERTY_REFS, formula_calls, property_definition
from .scalar_values import scoped_lookup
from .tokens import TokenType as T

OP = "DFM PROPERTY"
MERGE = "DFM PROPERTY MERGE"
SINGLETON = "DFM PROPERTY SINGLETON"
NET = "DFM PROPERTY NET"
OPS = {OP, MERGE, SINGLETON, NET}
PROPERTY_FAMILIES = OPS | {"DFM PROPERTY SELECT SECONDARY"}
_GEOMETRIC = (MEASUREMENTS.keys() - {"COUNT"}) | {"PERIM"+s for s in ("","X","Y","XP","YP")}
_SINGLE_OPTIONS = {"CORNER", "INSIDE", "GLOBALXY", "DBU"}
_MERGE_OPTIONS = {"ABUT", "MULTI", "NOMULTI", "EXACT"}
_VARIANT_OPTIONS = {MERGE: _MERGE_OPTIONS, SINGLETON: _SINGLE_OPTIONS, NET: frozenset()}
FLAGS = frozenset("INTERSECTING OVERLAP SINGULAR EXACT MULTI NOMULTI NOPUSH REGION FULLMATCH NODAL "
                  "UNMERGED PRESERVE NOPSEUDO CORNER CONNECTED GLOBALXY DBU NOHIER".split())
OPTIONS = FLAGS | {"SPLIT", "ABUT", "NOT", "INSIDE", "BY", "ACCUMULATE"}
TAILS = {"ALL", "PRIMARY", "ALSO", "OF", "ONLY", "ABSOLUTE"}
HEADS = OPTIONS | TAILS


def option_at(p, i):
    if not head(p, i, OPTIONS):
        return False
    word = p.tokens[i].value
    return word not in {"NOT", "INSIDE"} or head(
        p, p._next_non_newline_index(i+1), {"CONNECTED"} if word == "NOT" else {"OF"})


def _flag(p, choices):
    i = p._next_non_newline_index()
    if head(p, i, choices):
        p.pos = i+1
        return p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i)
    return None


def _option(p, i):
    key = p.tokens[i].value
    p.pos = i+1
    args = []
    if key in {"ABUT", "NOT"}:
        tail = "ALSO" if key == "ABUT" else "CONNECTED"
        phrase(p, (tail,), key)
        key += " "+tail
    elif key == "SPLIT":
        if mode := _flag(p, {"ALL", "PRIMARY"}):
            args.append(mode)
    elif key == "INSIDE":
        phrase(p, ("OF",), key)
        key = "INSIDE OF"
        args = window_coordinates(p, HEADS)
    elif key == "ACCUMULATE":
        if only := _flag(p, {"ONLY"}):
            args.append(only)
        j = p._next_non_newline_index()
        if not head(p,j,{"BY"}) or not head(p,p._next_non_newline_index(j+1),{"NET"}):
            p._field_error("ACCUMULATE requires BY NET", j)
    elif key == "BY":
        j = p._next_non_newline_index()
        if not head(p, j, {"NET", "CELL"}):
            p._field_error("BY requires NET or CELL", j)
        key += " "+p.tokens[j].value
        p.pos = j+1
        for flag in ("ONLY", "NOHIER"):
            if value := _flag(p,{flag}):
                args.append(value)
    return p._finish_node(ast.GeometryOption(key,args), i)


def parse(p, loc, op=OP):
    allowed = _VARIANT_OPTIONS.get(op)
    specific = allowed is not None
    layers, fields = [], []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if option_at(p,i) or p._field_definition(i) or specific and head(p,i,TAILS):
            break
        if t.type not in {T.IDENT,T.STRING,T.NUMBER} and t.raw not in {"(", "$"}:
            break
        if layers and t.type == T.IDENT and t.value in p._segmenter.config.infix_words and p.tokens[i+1].raw not in {":","::"}:
            break
        if specific and not layers and i != p.pos and (p._field_starts_statement(i) or p._segmenter.starts_infix_line(i)):
            break
        if i != p.pos and layers:
            if p._segmenter.starts_infix_line(i) or p._field_starts_statement(i):
                break
            end = p._segmenter.scan_name_end(i)
            if not specific and end is not None and p.tokens[end].type in {T.NEWLINE,T.EOF}:
                nxt = p._next_non_newline_index(end)
                if p.tokens[nxt].raw != "[" and not option_at(p,nxt):
                    break
        p.pos = i
        layers.append(p._parse_expression(50, context="layer"))
    if specific and not layers:
        label = "a primary layer" if op == MERGE else "an input layer"
        keep_infix_line(p,i,op,label)
        p._field_error(op+" requires "+label,i)
    while option_at(p, i := p._next_non_newline_index()):
        if specific and keep_infix_line(p,i,op):
            break
        if specific and p.tokens[i].value not in allowed:
            p._field_error("Unsupported "+op+" option",i)
        fields.append(_option(p, i))
    while p.tokens[i := p._next_non_newline_index()].raw == "[":
        p.pos = i
        fields.append(property_definition(p, HEADS))
    next_op = specific and keep_infix_line(p,i,op)
    if not next_op and (head(p,i,TAILS) or p.tokens[i].raw in {"!","==","!=",">",">=","<","<="}):
        p._field_error("Unexpected DFM property qualifier", i)
    if specific and not next_op and option_at(p,i):
        p._field_error(op+" does not allow this option after property definitions",i)
    if specific and fields:
        no_extra_field(p,op)
    return ast.DRCOp(op,layers,[],fields,**loc)


def fact_fields(op):
    yield from (("layer", x) for x in op.operands)
    for f in op.modifiers:
        if isinstance(f, ast.DfmPropertyDefinition):
            yield from (("scalar", c.value) for c in f.constraints)
            if f.tolerance is not None:
                yield "scalar", f.tolerance
        elif isinstance(f, ast.GeometryOption) and f.kind == "INSIDE OF":
            yield from (("scalar", x) for x in f.arguments)


def validate_virtual_inputs(v, op, scope):
    if not op.modifiers or not v.expression_contexts or not v.expression_contexts.has_virtual_property_layer:
        return
    singleton = op.op == SINGLETON
    first_secondary = 0 if singleton or op.op == NET else 1
    inputs = {key:(i,x) for i,x in enumerate(op.operands) if (key:=layer_operand_key(x)) is not None}
    origins = {}
    for name, args, call, parent, in_string, here in formula_calls(op.modifiers,scope,v.symbol_table.guards):
        if not args:
            continue
        x = args[0].layer if isinstance(args[0],ast.DfmLayerDerivation) else args[0]
        if (name in _GEOMETRIC or name == "NIPROPERTY") and (entry := inputs.get(layer_operand_key(x))):
            i,layer=entry
            key=here.branch_path,i
            if key not in origins:
                origins[key]=polygon_merge_state.property_origin(layer,polygon_merge_state.origin_lookup(v,here))
            origin=origins[key]
            if origin and name in _GEOMETRIC and (origin==polygon_merge_state.INDEXED or
                    not origin & polygon_merge_state.PHYSICAL and i>=first_secondary):
                v.error("semantic.property.virtual_geometry", "A virtual layer has no geometry to measure", x)
            if origin and name=="NIPROPERTY" and not origin & polygon_merge_state.INDEXED and (i>=first_secondary or op.op==MERGE):
                v.error("semantic.property.net_index", "NIPROPERTY requires a net-indexed property layer", x)
        if singleton and (name == "NETPROPERTY" and len(args)==2 or
                          name in {"NETID","GLOBALNETID"} and len(args)==1 and parent!="VNETID" or
                          name=="PSNETID" and len(args)==1 and parent!="VSTRING" or
                          name in {"SPROPERTY","PSPROPERTY"} and len(args)==2 and not in_string):
            v.error("semantic.property.ordinal", "This function requires an ordinal on a secondary layer in this context", call)


def validate(v, op, scope):
    from .offgrid import layer_lookup
    kind = layer_lookup(v, scope)
    number = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    options = [f for f in op.modifiers if isinstance(f, ast.GeometryOption)]
    flags = {f.kind for f in options}
    only = any(f.kind in {"BY NET", "BY CELL"} and any(x.kind == "ONLY" for x in f.arguments) for f in options)
    modes = {"NODAL", "INTERSECTING", "OVERLAP"}
    inputs = [layer_operand_key(x) for x in op.operands]
    formals = set(scope.macro_owner.params) if scope.macro_owner else set()
    dynamic = any(k is None or k[1] in formals for k in inputs)
    seen, prior = set(), set()
    merge = op.op == MERGE
    no_primary = op.op in {SINGLETON, NET}

    def issue(code, message, site):
        v.error("semantic.property."+code, message, site)

    if merge and op.operands:
        lookup = polygon_merge_state.lookup_for(v,scope)
        if all(polygon_merge_state.state(x,lookup) == "merged" for x in op.operands):
            issue("unmerged","DFM PROPERTY MERGE requires at least one unmerged polygon input",op.operands[0])

    for f in options:
        k = f.kind
        problem = None
        if k in seen and k != "INSIDE OF":
            problem = "Repeated property option"
        elif merge:
            if k in {"MULTI","NOMULTI"} and seen & {"MULTI","NOMULTI"}:
                problem = "Choose only one merge clustering mode"
        elif k == "NOHIER":
            problem = "NOHIER requires BY NET or BY CELL"
        elif (k in modes and seen & modes or k in {"MULTI","NOMULTI"} and seen & {"MULTI","NOMULTI"} or
              k == "REGION" and seen & {"EXACT","FULLMATCH"} or k in {"EXACT","FULLMATCH"} and "REGION" in seen):
            problem = "Incompatible clustering options"
        elif k in {"ABUT ALSO","SINGULAR","EXACT","REGION","FULLMATCH"} and "OVERLAP" not in flags:
            problem = "This option requires OVERLAP"
        elif k in {"MULTI","NOMULTI","NOPUSH"} and not flags & {"OVERLAP","NODAL"}:
            problem = "This option requires OVERLAP or NODAL"
        elif k == "SINGULAR" and "ABUT ALSO" not in flags:
            problem = "SINGULAR requires ABUT ALSO"
        elif k in {"CONNECTED","NOT CONNECTED"} and (len(inputs)<2 or "NODAL" in flags or seen & {"CONNECTED","NOT CONNECTED"}):
            problem = "Connectivity filters require multiple inputs and compatible clustering"
        elif k == "CORNER" and len(inputs) != 1:
            problem = "CORNER requires a single input"
        elif k in {"ACCUMULATE","PRESERVE"} and only:
            problem = "This option requires object properties"
        if problem:
            issue("option",problem,f)
        seen.add(k)
    first_kind = None
    for i,x in enumerate(op.operands):
        g = kind(x)
        if g is None:
            continue
        if (merge and g!="polygon" or not no_primary and len(inputs)>1 and not flags & {"NODAL","OVERLAP"} and g!="polygon" or
                "NODAL" in flags and g=="error" or "EXACT" in flags and first_kind is not None and g!=first_kind):
            issue("layer_kind","Input layer type is incompatible with the clustering mode",x)
        if not i and g!="error":
            for f in options:
                if f.kind=="SPLIT" and f.arguments and f.arguments[0].kind=="PRIMARY":
                    issue("layer_kind","SPLIT PRIMARY requires an error edge cluster",x)
        if first_kind is None:
            first_kind = g

    for f in op.modifiers:
        if not isinstance(f,ast.DfmPropertyDefinition):
            continue
        check_interval(v, f.constraints, "semantic.property.interval", number)
        for name,args,n,_,_,_ in formula_calls(f.expression,scope,v.symbol_table.guards):
            if name == "PSNETID" and "INSIDE OF" in flags:
                issue("window_function","PSNETID is incompatible with INSIDE OF",n)
            if name in LABEL_INDEX:
                valid = (len(args)==1 if name in PROPERTY_REFS else len(args)==3 if name=="NIPROPERTY" else 2<=len(args)<=3)
                if not valid:
                    issue("arity","Invalid number of property function arguments",n)
            if name in PROPERTY_REFS and args and isinstance(args[0],ast.StringLiteral):
                label = args[0].value
                if label=="-" or (label not in prior and label.upper() not in formals and "$" not in label):
                    issue("reference","Expected an earlier named property in this operation",args[0])
            if name in LAYER_FUNCTIONS and args:
                x = args[0]
                if isinstance(x,ast.DfmLayerDerivation):
                    if "NODAL" in flags:
                        issue("derivation","NODAL does not support layer derivation indicators",x)
                    x = x.layer
                key = layer_operand_key(x)
                if key is not None and not dynamic and key[1] not in formals and key not in (inputs[1:] if name=="NIPROPERTY" and not (merge or no_primary) else inputs):
                    issue("input","Function requires a secondary input" if name=="NIPROPERTY" else "Function layer is not an operation input",x)
        prior.add(f.name.value)
