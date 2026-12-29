"""Independent source expectation for single-line angle checks with literal bounds."""
def expected(row, following, T):
    neg = row[0].value == "NOT"
    i = int(neg)
    if (len(row)<i+4 or row[i].type!=T.IDENT or row[i].value!="ANGLE" or row[i+1].type!=T.IDENT
            or following.value in {"<", ">", "<=", ">=", "==", "!=", "OBTUSE", "TOLERANCE", "PATH_CENTERLINE"}):
        return None
    layer = row[i+1]
    i += 2
    bounds = []
    while i+1<len(row) and row[i].raw in {"<", ">", "<=", ">=", "==", "!="} and row[i+1].type==T.NUMBER:
        op, val = row[i:i+2]
        bounds.append((op.raw, op.offset, val.value, val.offset, val.end_offset))
        i += 2
    options = []
    if i<len(row) and row[i].value=="OBTUSE":
        options.append(("OBTUSE",row[i].offset,row[i].end_offset))
        i += 1
    if i+1<len(row) and [t.value for t in row[i:i+2]]==["PATH_CENTERLINE","ONLY"]:
        options.append(("PATH_CENTERLINE ONLY",row[i].offset,row[i+1].end_offset))
        i += 2
    if not bounds or i!=len(row):
        return None
    return ("UnaryOp" if neg else "ConstrainedExpr","angle",layer.raw.upper(),layer.offset,layer.end_offset,
            tuple(bounds),tuple(options),row[-1].end_offset)


def actual(node, native, end=None):
    get = (lambda n,k: n.get(k)) if native else (lambda n,k: getattr(n,k,None))
    kind = (lambda n: n.get("type") if isinstance(n,dict) else None) if native else (lambda n: type(n).__name__)
    span = (lambda n: n["span"]) if native else (lambda n: n)
    def pos(n, side):
        return get(span(n), side+"_offset")
    t = kind(node)
    n = get(node,"operand") if t=="UnaryOp" and get(node,"op")=="NOT" else node
    if kind(n)!="ConstrainedExpr":
        return None
    base = get(n,"expr")
    if kind(base)!="UnaryOp" or get(base,"op")!="ANGLE":
        return None
    layer = get(base,"operand")
    if kind(layer)!="LayerRef":
        return None
    bs = []
    for b in get(n,"constraints"):
        val = get(b,"value")
        if kind(val)!="NumberLiteral":
            return None
        bs.append((get(b,"op"),pos(b,"start"),get(val,"value"),pos(val,"start"),pos(val,"end")))
    ms = []
    for m in get(n,"modifiers"):
        if kind(m)!="GeometryOption":
            return None
        ms.append((get(m,"kind"),pos(m,"start"),pos(m,"end")))
    return (t,"angle",get(layer,"name"),pos(layer,"start"),pos(layer,"end"),tuple(bs),tuple(ms),
            pos(node,"end") if end is None else end)
