"""Layout inclusion and exclusion windows formed from cells or original layers."""
from . import ast
from .layout_cell_lists import cell_field, check_exact_list, name_value
from .layout_extents import original_layer_list
from .measurement_fields import argument, atom_end, head, keep_infix_line
from .scalar_values import constant_number, scoped_lookup
from .semantic_original_layers import require_original, validate_original_operand
from .tokens import TokenType as T

WINDOW = ("LAYOUT", "WINDOW", "CELL")
WINDEL = ("LAYOUT", "WINDEL", "CELL")
LAYER_HEADS = {("LAYOUT",mode,"LAYER") for mode in ("WINDOW","WINDEL")}
HEADS = {WINDOW, WINDEL} | LAYER_HEADS
_KEYS = {"LIST", "HALO", "OVER", "HIER", "PRESERVE", "BY", "PRIMARY", "ORIGINAL", "OCCUPIED"}
_PREFIX = "semantic.window_cell."


def _next_infix(p, i, keys=_KEYS):
    """After the last required name, leave both operands of a following operation intact."""
    if p.tokens[i].type not in {T.IDENT,T.STRING,T.NUMBER}:
        return False
    end = atom_end(p,i)
    seg = p._segmenter
    if (end is None or p.tokens[end].type != T.IDENT or
            p.tokens[end].value not in seg.config.infix_words and p.tokens[end].value != "NOT" or
            p.tokens[end].value in keys or p.tokens[end+1].raw in {":","::"}):
        return False
    rhs = p._next_non_newline_index(end+1)
    return seg.can_start_expression_token(p.tokens[rhs]) and not (head(p,rhs,keys) or p._field_definition(rhs))


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    exclusion = tuple(words) == WINDEL
    op = " ".join(words)
    if tuple(words) in LAYER_HEADS:
        args = original_layer_list(p, (), lambda p,i: _next_infix(p,i,()))
        if not args:
            i = p._next_non_newline_index()
            keep_infix_line(p,i,op,"an original layer")
            p._field_error(op+" requires an original layer",i)
        return ast.Directive(keywords=words,arguments=args,**p._loc(start))
    args = []

    def option(i, kind, children):
        return p._finish_node(ast.GeometryOption(kind,children), i)

    def take(word):
        j = p._next_non_newline_index()
        if not head(p,j,{word}):
            return False
        p.pos = j+1
        return True

    def literal(*, layer=False, list_name=False, optional=False):
        i = p._next_non_newline_index()
        if optional and _next_infix(p,i):
            return None
        value = cell_field(p,i,_KEYS,layer=layer,list_name=list_name)
        if layer and value is not None and p.pos == i+1 and p.tokens[i].type == T.NUMBER:
            p._field_error("Expected a layer name, not a layer number",i)
        return value

    i = p._next_non_newline_index()
    if head(p,i,{"LIST"}):
        p.pos = i+1
        j = p._next_non_newline_index()
        name = None if p.tokens[j].raw == "$" else literal(list_name=True)
        if name is None:
            p._field_error("LIST requires a literal cell list name",j)
        args.append(option(i,"LIST",[name]))
    else:
        while (name := literal(optional=bool(args))) is not None:
            args.append(name)
        if not args:
            p._field_error(op+" requires a cell name or LIST",i)

    while True:
        i = p._next_non_newline_index()
        if not head(p,i,_KEYS):
            if literal(optional=True) is not None:
                p._field_error("Unexpected extra window field",i)
            break
        key = p.tokens[i].value
        p.pos = i+1
        children = []
        if key == "HIER" and exclusion:
            j = p._next_non_newline_index()
            if head(p,j,{"PRESERVE"}):
                p.pos = j+1
                layers = []
                while (layer := literal(layer=True,optional=bool(layers))) is not None:
                    layers.append(layer)
                if not layers:
                    p._field_error("HIER PRESERVE requires an original layer")
                children.append(option(j,"PRESERVE",layers))
        elif key == "BY":
            if not take("LAYER"):
                p._field_error("Expected LAYER after BY")
            layer = literal(layer=True)
            if layer is None:
                p._field_error("BY LAYER requires a named layer")
            children.append(layer)
            key = "BY LAYER"
            j = p._next_non_newline_index()
            if head(p,j,{"PRIMARY"}):
                p.pos = j+1
                children.append(option(j,"PRIMARY",[]))
        elif key == "ORIGINAL":
            if take("OCCUPIED"):
                key = "ORIGINAL OCCUPIED"
        elif key == "HALO":
            if not exclusion and take("OVER"):
                key = "HALO OVER"
            children.append(argument(p,_KEYS,key,"a distance",numeric=True,keep_next=True))
        else:
            p._field_error("Unexpected "+key+" in "+op,i)
        args.append(option(i,key,children))
    return ast.Directive(keywords=words,arguments=args,**p._loc(start))


def fields(node):
    """The name of a cell or an original-layer pattern is not an unresolved reference."""
    if tuple(node.keywords) in LAYER_HEADS:
        yield from (("layer",x) for x in node.arguments)
        return
    for arg in node.arguments:
        if not isinstance(arg,ast.GeometryOption):
            yield "literal",arg
        elif arg.kind == "HIER":
            for preserve in arg.arguments:
                for layer in preserve.arguments:
                    pattern = isinstance(layer,ast.StringLiteral) and "*" in layer.value
                    yield "literal" if pattern else "layer",layer
        elif arg.kind == "BY LAYER":
            yield "layer",arg.arguments[0]
        elif arg.arguments:
            yield "literal" if arg.kind == "LIST" else "scalar",arg.arguments[0]


def validate(v, node, scope):
    if tuple(node.keywords) in LAYER_HEADS:
        for layer in node.arguments:
            validate_original_operand(v,layer,scope," ".join(node.keywords),"semantic.window_layer.")
            v._validate_value(layer,scope,context="layer")
        return
    exclusion = tuple(node.keywords) == WINDEL
    seen = set()
    hierarchy = any(isinstance(f,ast.GeometryOption) and f.kind=="HIER" for f in node.arguments)
    for field in node.arguments:
        if not isinstance(field,ast.GeometryOption):
            value = name_value(field)
            if not value or isinstance(field,ast.LayerRef) and value == "$":
                v.error(_PREFIX+"cell_name","Expected a nonempty cell or string variable name",field)
            continue
        key = field.kind.split()[0]
        if key in seen or key in {"BY","ORIGINAL"} and seen & {"BY","ORIGINAL"}:
            v.error(_PREFIX+"conflict","Repeated or incompatible window option",field)
        seen.add(key)
        if key == "LIST":
            check_exact_list(v,field.arguments[0],scope,_PREFIX)
        elif key == "HALO":
            x = field.arguments[0]
            val = constant_number(x,lookup=scoped_lookup(v.scalar_values,scope,v.symbol_table.guards),on_error=v.error)
            if val is not None and val <= 0:
                v.error(_PREFIX+"distance","HALO distance must be positive",x)
            v._validate_value(x,scope,context="scalar")
        elif key == "BY" and exclusion and not hierarchy:
            v.error(_PREFIX+"hier","WINDEL CELL BY LAYER requires HIER",field)
        if key in {"HIER","BY"}:
            layers = field.arguments[:1] if key == "BY" else (x for f in field.arguments for x in f.arguments)
            for layer in layers:
                name = name_value(layer)
                if not name:
                    v.error(_PREFIX+"layer_name","Expected a nonempty layer name",layer)
                elif key != "HIER" or not (isinstance(layer,ast.StringLiteral) and "*" in name):
                    if isinstance(layer,ast.StringLiteral) or not name.startswith("$"):
                        v._warn_unknown_layer(_PREFIX+"unknown_layer",name,layer,scope,named=True)
                    if key == "HIER":
                        require_original(v,layer,scope,_PREFIX+"original_layer","HIER PRESERVE requires an original input layer")
