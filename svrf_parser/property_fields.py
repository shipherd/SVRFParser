"""Property labels, measurement expressions and trailing bounds shared by DFM commands."""

from . import ast
from .conditional_fields import OPENERS
from .measurement_fields import argument, bounds
from .tokens import TokenType as T

DERIVATIONS = {"EDGE", "EXTENT", "EXTENT_EDGE"}
# Minimum arity and allowed input kinds in ANALYZE. Empty kinds are property-only.
MEASUREMENTS = {family+suffix: (1, (kind,))
                for family,kind in (("EC","error"),("EW","error"),("LENGTH","edge"),("PERIMETER","polygon"))
                for suffix in ("","X","Y","XP","YP")}
MEASUREMENTS.update({"AREA": (0, ("polygon","error")), "PERIMETER": (0, ("polygon",)),
                     "COUNT": (1, ("polygon","edge","error")), "EWP": (1, ("error",))})
MEASUREMENTS.update((name, (1, ())) for name in ("ANGLE","ECBEGIN","ECEND","ECMIN","ECMAX"))
_ACCESS = {"PROPERTY", "SPROPERTY", "PSPROPERTY", "SVPROPERTY", "VPROPERTY", "NETPROPERTY", "NETVPROPERTY"}
PROPERTY_REFS = {name+"_REF" for name in _ACCESS}
LAYER_FUNCTIONS = (MEASUREMENTS.keys() | _ACCESS | {"NIPROPERTY", "NETID", "PSNETID", "GLOBALNETID", "ORDINAL", "NARAC"}
                   | {"PERIM"+suffix for suffix in ("", "X", "Y", "XP", "YP")})
LABEL_INDEX = {**dict.fromkeys(_ACCESS | {"NIPROPERTY"}, 1), **dict.fromkeys(PROPERTY_REFS, 0)}


def value_fields(node):
    """Keep layer and property arguments typed even under scalar arithmetic."""
    if isinstance(node, ast.DfmFormulaChoice):
        return [(x,"dfm_value") for x in (*node.then_body,*node.else_body)]
    if isinstance(node, ast.FuncCall):
        return [(arg, "layer" if i == 0 and node.name in LAYER_FUNCTIONS else
                 "literal" if isinstance(arg, ast.StringLiteral) else "dfm_value")
                for i, arg in enumerate(node.args)]
    if isinstance(node, ast.UnaryOp):
        return [(node.operand, "dfm_value")]
    if isinstance(node, ast.BinaryOp):
        return [(node.left, "dfm_value"), (node.right, "dfm_value")]
    return None


def formula_calls(fields, scope, guards):
    """Visit calls in reachable alternatives without treating the preprocessor as a function."""
    pending = [(fields, None, False, scope)]
    while pending:
        n, parent, in_string, here = pending.pop()
        if isinstance(n, ast.FuncCall):
            yield n.name, n.args, n, parent, in_string, here
            pending.extend((x, n.name, in_string or n.name == "VSTRING", here) for x in reversed(n.args))
            continue
        if isinstance(n, (list, tuple)):
            children = n
        elif isinstance(n, ast.DfmPropertyDefinition):
            children = (n.expression,)
        elif isinstance(n, ast.DfmSelectClause):
            children = n.properties
        elif isinstance(n, ast.DfmFormulaChoice):
            for side,arm in ((False,n.else_body),(True,n.then_body)):
                child=here.child((id(n),side))
                if not guards or guards.resolve(child.branch_path) is not None:
                    pending.append((arm[0],parent,in_string,child))
            continue
        elif isinstance(n, ast.BracketExpr):
            children = n.items
        elif isinstance(n, ast.ConstrainedExpr):
            children = (n.expr,)
        elif isinstance(n, ast.BinaryOp):
            children = (n.left,n.right)
        elif isinstance(n, ast.UnaryOp):
            children = (n.operand,)
        else:
            continue
        pending.extend((x,None,in_string,here) for x in reversed(children))


def layer_name(p):
    start = p.pos
    name = p._parse_name()
    last = p.pos-1
    colon = p._segmenter.previous_non_newline_index(last-1) if last > start else start
    derived = (colon > start and p.tokens[colon].raw == ":" and p.tokens[last].type == T.IDENT
               and p.tokens[last].value in DERIVATIONS)
    end = colon if derived else p.pos
    value = name[:-(1+len(p.tokens[last].value))] if derived else name
    literal = p.tokens[start].type == T.STRING and p._next_non_newline_index(start+1) >= end
    base = p._finish_node(ast.StringLiteral(value) if literal else ast.LayerRef(value), start, end)
    return p._finish_node(ast.DfmLayerDerivation(base, p.tokens[last].value), start) if derived else base


def property_choice(p):
    start = p.pos
    token,name,value,negated = p._ifdef_header()
    if not name:
        p._field_error("A property expression conditional requires a symbol",start)
    n = ast.DfmFormulaChoice(name=name,value=value,negated=negated,expression_test=token.value=="#IFDEF_EXP")
    for arm, closer in ((n.then_body,"#ELSE"),(n.else_body,"#ENDIF")):
        p.pos = p._next_non_newline_index()
        arm.append(p._parse_expression(0,stop_tokens={"]",",",")"},stop_on_newline=False,context="dfm_property"))
        p.pos = p._next_non_newline_index()
        if not p._match(T.PREPROCESSOR,closer):
            p._field_error("Expected "+closer+" after property expression",p.pos)
        if p._cur().type not in {T.NEWLINE,T.EOF}:
            p._field_error("Unexpected text after "+closer,p.pos)
    return p._finish_node(n,start)


def property_atom(p):
    start = p.pos
    value = layer_name(p)
    if not isinstance(value, ast.LayerRef) or not p._take_field_token(T.SYMBOL, "("):
        return value
    name, args = value.name, []
    while not p._take_field_token(T.SYMBOL, ")"):
        i = p._next_non_newline_index()
        p.pos = i
        end = i
        if LABEL_INDEX.get(name) == len(args) and (p.tokens[i].type in {T.IDENT,T.NUMBER} or p.tokens[i].raw in {"+","-"}):
            end += 1
            while (p.tokens[end].type in {T.IDENT,T.NUMBER} or p.tokens[end].raw in {":","::",".","-","+"}) and (
                    p.tokens[end-1].end_offset == p.tokens[end].offset):
                end += 1
        if end != i and p.tokens[p._next_non_newline_index(end)].raw in {",", ")"}:
            p.pos = end
            args.append(p._finish_node(ast.StringLiteral("".join(t.raw for t in p.tokens[i:end])), i))
        else:
            args.append(p._parse_expression(0, stop_tokens={",", ")"}, stop_on_newline=False))
        if not p._take_field_token(T.SYMBOL, ","):
            if not p._take_field_token(T.SYMBOL, ")"):
                p._field_error("Expected comma or ) in DFM property function")
            break
        i = p._next_non_newline_index()
        if p.tokens[i].raw == ")":
            p._field_error("Expected a DFM function argument after comma", i)
    return p._finish_node(ast.FuncCall(name, args), start)


def property_definition(p, heads):
    start = p.pos
    p.pos += 1
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type not in (T.IDENT, T.NUMBER, T.STRING) and t.raw not in {"+", "-"}:
        p._field_error("Expected a DFM property name", i)
    end = i+1
    if t.type != T.STRING:
        while (p.tokens[end].type not in {T.NEWLINE, T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}
               and p.tokens[end].raw not in {"=", "[", "]", "{", "}"}
               and p.tokens[end-1].end_offset == p.tokens[end].offset):
            end += 1
    p.pos = end
    label = t.value if t.type == T.STRING else "".join(x.raw for x in p.tokens[i:end])
    name = p._finish_node(ast.StringLiteral(label), i)
    if not p._take_field_token(T.SYMBOL, "="):
        p._field_error("DFM property name requires =")
    p.pos = p._next_non_newline_index()
    t = p.tokens[p.pos]
    if t.raw in {"]", "}"} or t.type == T.EOF or t.type == T.PREPROCESSOR and t.value not in OPENERS:
        p._field_error("DFM property requires an expression", p.pos)
    value = p._parse_expression(0, stop_tokens={"]"}, stop_on_newline=False, context="dfm_property")
    if not p._take_field_token(T.SYMBOL, "]"):
        p._field_error("DFM property expression requires ]")
    negated = p._take_field_token(T.SYMBOL, "!")
    checks = bounds(p, heads, "DFM property", numeric=True, keep_next=True)
    absolute = p._take_field_token(T.IDENT, "ABSOLUTE")
    if (negated or absolute) and not checks:
        p._field_error("DFM property requires a constraint")
    tol = argument(p, heads, "", "", optional=True, numeric=True, keep_next=True) if absolute else None
    return p._finish_node(ast.DfmPropertyDefinition(name, value, bool(negated), checks, bool(absolute), tol), start)
