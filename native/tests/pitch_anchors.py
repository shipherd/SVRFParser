"""Source fields and offsets in simple numeric DFM PITCH operations."""
from decimal import Decimal, InvalidOperation


def collect(rows, line, tokens, end, T):
    a = 2 if len(line)>2 and line[1].raw in {"=", "{"} else 0
    if a>=len(line) or line[a].type!=T.IDENT or line[a].value!="DFM":
        return
    i = end-len(line)+a
    fields = []
    while i<len(tokens) and len(fields)<9:
        t=tokens[i]; i+=1
        if t.type!=T.NEWLINE:
            fields.append(t)
    if len(fields)!=9 or any(t.type!=T.IDENT for t in (fields[1],fields[2],fields[3],fields[4],fields[6],fields[8])):
        return
    if ([fields[i].value for i in (1,4,6)]!=["PITCH","MINWIDTH","MINSPACE"]
            or fields[8].value not in {"HORIZONTAL","VERTICAL"} or any(fields[i].type!=T.NUMBER for i in (5,7))):
        return
    layers=tuple((t.raw.upper(),t.offset,t.end_offset) for t in fields[2:4])
    options=[]
    for k in (4,6):
        key,n=fields[k:k+2]
        try:
            value=Decimal(n.raw)
        except InvalidOperation:
            return
        options.append((key.raw.upper(),key.offset,n.end_offset,((value,n.offset,n.end_offset),)))
    axis=fields[8]
    options.append((axis.raw.upper(),axis.offset,axis.end_offset,()))
    rows[fields[0].offset]=("DRCOp","pitch",axis.end_offset,layers,tuple(options))


def actual(node, native, end):
    def get(x,k):
        return x[k] if native else getattr(x,k)
    def span(x):
        s=x["span"] if native else x
        return get(s,"start_offset"),get(s,"end_offset")
    def kind(x):
        return x.get("type") if native and isinstance(x,dict) else type(x).__name__
    layers,options=get(node,"operands"),get(node,"modifiers")
    if get(node,"op")!="DFM PITCH" or get(node,"constraints") or any(kind(x)!="LayerRef" for x in layers):
        return None
    result=[]
    for f in options:
        if kind(f)!="GeometryOption":return None
        args=get(f,"arguments")
        if any(kind(x)!="NumberLiteral" for x in args):return None
        result.append((get(f,"kind"),*span(f),tuple((Decimal(str(get(x,"value"))),*span(x)) for x in args)))
    return ("DRCOp","pitch",end,tuple((get(x,"name"),*span(x)) for x in layers),tuple(result))
