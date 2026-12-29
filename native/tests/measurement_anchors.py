"""Source positions of complete, simple constrained layer measurements."""

OPS = {"AREA","LENGTH","PERIMETER","VERTEX"}
SCALAR_CALLS = OPS-{"VERTEX"}
COMPARISONS = {"<","<=",">",">=","==","!="}


def collect(rows, line, T):
    if len(line)<6 or line[0].type!=T.IDENT or line[1].raw not in {"=","{"}:
        return
    a,b,*rest=line[2:]
    if a.type==T.IDENT and a.value in SCALAR_CALLS and b.raw=="(" and rest and rest[0].raw==")":
        op=a.value
        child=("FuncCall",a.offset,rest[0].end_offset)
        rest=rest[1:]
    else:
        first=a.type==T.IDENT and a.value in OPS
        word,layer=(a,b) if first else (b,a)
        op=word.value
        if op not in OPS or word.type!=T.IDENT or layer.type not in {T.IDENT,T.STRING,T.NUMBER}: return
        kind={T.IDENT:"LayerRef",T.STRING:"StringLiteral",T.NUMBER:"NumberLiteral"}[layer.type]
        child=("UnaryOp",a.offset,b.end_offset,kind,layer.value,layer.offset,layer.end_offset)
    if rest and rest[-1].raw=="}": rest=rest[:-1]
    if not rest or len(rest)%2: return
    if any(c.raw not in COMPARISONS or v.type!=T.NUMBER for c,v in zip(rest[::2],rest[1::2])): return
    if child[0]=="UnaryOp":
        bounds=tuple((c.raw,v.value,c.offset,v.end_offset,v.offset) for c,v in zip(rest[::2],rest[1::2]))
        rows[a.offset]=("DRCOp","measure_base",op,a.offset,rest[-1].end_offset,child[3:],bounds)
        return
    rows[a.offset]=("ConstrainedExpr","measure_base",op,child,tuple((c.raw,v.value) for c,v in zip(rest[::2],rest[1::2])))


def actual(node, native):
    def get(v,k):
        return v[k] if native else getattr(v,k)
    def kind(v):
        return get(v,"type") if native else type(v).__name__
    def span(v):
        s=v["span"] if native else v
        return get(s,"start_offset"),get(s,"end_offset")
    if kind(node)=="DRCOp":
        args,cs=get(node,"operands"),get(node,"constraints")
        op=get(node,"op")
        if op not in OPS or len(args)!=1 or get(node,"modifiers"): return None
        layer=args[0]; k=kind(layer)
        if k not in {"LayerRef","NumberLiteral","StringLiteral"}: return None
        if any(kind(get(c,"value"))!="NumberLiteral" for c in cs): return None
        child=(k,get(layer,"name" if k=="LayerRef" else "value"),*span(layer))
        bounds=tuple((get(c,"op"),get(get(c,"value"),"value"),*span(c),span(get(c,"value"))[0]) for c in cs)
        return ("DRCOp","measure_base",op,*span(node),child,bounds)
    if kind(node)!="ConstrainedExpr": return None
    base=get(node,"expr")
    if kind(base)=="FuncCall" and not get(base,"args"):
        op=get(base,"name")
        child=("FuncCall",*span(base))
    elif kind(base)=="UnaryOp":
        op=get(base,"op"); layer=get(base,"operand"); k=kind(layer)
        if k not in {"LayerRef","NumberLiteral","StringLiteral"}: return None
        child=("UnaryOp",*span(base),k,get(layer,"name" if k=="LayerRef" else "value"),*span(layer))
    else: return None
    cs=get(node,"constraints")
    if get(node,"modifiers") or any(kind(get(c,"value"))!="NumberLiteral" for c in cs): return None
    return ("ConstrainedExpr","measure_base",op,child,tuple((get(c,"op"),get(get(c,"value"),"value")) for c in cs))
