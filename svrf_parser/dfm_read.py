"""Read properties from original layout layers or convert original text to properties."""

from . import ast
from .keywords import _SVRF_KEYWORDS
from .measurement_fields import argument, head, keep_infix_line, no_extra_field, phrase, resume_before_field, scalar_end
from .semantic_original_layers import validate_original_operand
from .tokens import TokenType as T

OP = "DFM READ"
TEXT = "DFM TEXT"
_PROPERTY = {"PROPERTY"}
_TYPES = {"STRING", "NUMBER", "VECTOR", "VSTRING"}
_TEXT_HEADS = _PROPERTY | {"PRIMARY", "ONLY", "STRING", "INVALID", "NUMBER"}


def _property_head(p, i):
    return head(p, i, _PROPERTY)


def _attribute(p, i, value_end):
    t = p.tokens[i]
    if t.type == T.NUMBER or t.raw in {"(", "$", "+", "-"}:
        return True
    if t.type != T.IDENT or t.value in _SVRF_KEYWORDS:
        return False
    # Compact arithmetic can also be a literal name. Require a separate name
    # before interpreting it as an attribute.
    compact = p._compact_field_end(i, path=False)
    if compact != i+1 and (value_end is None or value_end < compact):
        return False
    end = i+1 if compact == i+1 else value_end
    j = p._next_non_newline_index(end)
    u = p.tokens[j]
    if u.raw in {"+", "-", "*", "/"}:
        return end == i+1
    return ((u.type==T.STRING or u.type==T.IDENT and u.value not in _SVRF_KEYWORDS
             and not p._field_starts_statement(j)) and not p._field_definition(j)
            and (j == end or not p._segmenter.starts_infix_line(j)))


def _property(p, start):
    i = p._next_non_newline_index()
    if not head(p,i,_TYPES):
        p._field_error("PROPERTY requires STRING, NUMBER, VECTOR or VSTRING",i)
    p.pos = i+1
    fields = [p._finish_node(ast.GeometryOption(p.tokens[i].value,[]),i)]
    i = p._next_non_newline_index()
    value_end = scalar_end(p, i, _property_head)
    if _attribute(p,i,value_end):
        if value_end is None and not p._field_definition(i):
            p.pos = i
            p._field_error("PROPERTY requires a numeric attribute", i)
        fields.append(argument(p,_PROPERTY,"PROPERTY","a numeric attribute",numeric=True,keep_next=True))
    fields.append(_property_name(p))
    return p._finish_node(ast.GeometryOption("PROPERTY",fields),start)


def _property_name(p):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    keep_infix_line(p,i,"PROPERTY","a property name")
    if t.type not in {T.IDENT,T.STRING} or p._field_definition(i):
        p._field_error("PROPERTY requires a property name",i)
    if t.type==T.IDENT and t.value in _SVRF_KEYWORDS and p._compact_field_end(i,path=False)==i+1:
        p._field_error("Quote a property name that conflicts with an SVRF keyword",i)
    name = p._literal_field(path=False)
    if name is None:
        p._field_error("PROPERTY requires a property name",i)
    if not name:
        p._field_error("PROPERTY requires a nonempty property name",i)
    return p._finish_node(ast.StringLiteral(str(name)),i)


def _original_layer(p,op,heads):
    resume_before_field(p,1,heads)
    i = p._next_non_newline_index()
    signed = p.tokens[i].raw in {"+", "-"} and p.tokens[i+1].type == T.NUMBER
    return argument(p,heads,op,"an original layer",layer=not signed,bp=50,keep_next=True)


def parse(p,loc):
    layer = _original_layer(p,OP,_PROPERTY)
    props = []
    while True:
        i = p._next_non_newline_index()
        if keep_infix_line(p,i,OP,None if props else "PROPERTY"):
            break
        if not head(p,i,_PROPERTY):
            if not props:
                p._field_error("DFM READ requires PROPERTY",i)
            break
        p.pos = i+1
        props.append(_property(p,i))
    no_extra_field(p, OP)
    return ast.DRCOp(OP,[layer],[],props,**loc)


def parse_text(p,loc):
    layer = _original_layer(p,TEXT,_TEXT_HEADS)
    fields = []
    i = p._next_non_newline_index()
    keep_infix_line(p,i,TEXT,"PROPERTY")
    if head(p,i,{"PRIMARY"}):
        p.pos = i+1
        phrase(p,("ONLY",),"PRIMARY")
        fields.append(p._finish_node(ast.GeometryOption("PRIMARY ONLY",[]),i))
        i = p._next_non_newline_index()
    if not head(p,i,_PROPERTY):
        keep_infix_line(p,i,TEXT,"PROPERTY")
        p._field_error("DFM TEXT requires PROPERTY",i)
    p.pos = i+1
    j = p._next_non_newline_index()
    if not head(p,j,{"STRING","NUMBER","INVALID"}):
        keep_infix_line(p,j,"PROPERTY","STRING, NUMBER or INVALID NUMBER")
        p._field_error("PROPERTY requires STRING, NUMBER or INVALID NUMBER",j)
    kind = p.tokens[j].value
    p.pos = j+1
    if kind == "INVALID":
        phrase(p,("NUMBER",),"INVALID")
        kind = "INVALID NUMBER"
    mode = p._finish_node(ast.GeometryOption(kind,[]),j)
    label = _property_name(p)
    fields.append(p._finish_node(ast.GeometryOption("PROPERTY",[mode,label]),i))
    j = p._next_non_newline_index()
    if head(p,j,_TEXT_HEADS) and not keep_infix_line(p,j,TEXT):
        p._field_error("The property name must be last in DFM TEXT",j)
    no_extra_field(p,TEXT)
    return ast.DRCOp(TEXT,[layer],[],fields,**loc)


def validate(v,op,scope):
    if not op.operands:
        return
    layer = op.operands[0]
    prefix = "semantic.dfm_text." if op.op == TEXT else "semantic.dfm_read."
    validate_original_operand(v, layer, scope, op.op, prefix)
