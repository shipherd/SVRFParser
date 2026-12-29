"""Independent source fields for translations and literal-angle rotations."""


def expected(tokens, i, T):
    if i+4 >= len(tokens) or tokens[i+1].type != T.IDENT or tokens[i+2].value != "BY":
        return None
    layer, by = tokens[i+1:i+3]
    j = i+3
    axes = []
    for _ in range(2):
        start = tokens[j]
        grouped = start.raw == "("
        j += grouped
        negated = grouped and j < len(tokens) and tokens[j].raw == "-"
        j += negated
        if j >= len(tokens) or tokens[j].type not in (T.NUMBER, T.IDENT):
            return None
        value = tokens[j]
        j += 1
        if grouped:
            if j >= len(tokens) or tokens[j].raw != ")":
                return None
            j += 1
        end = tokens[j-1].end_offset
        if value.type == T.NUMBER:
            axis = ("NumberLiteral", -value.value if negated else value.value)
        elif negated:
            axis = ("UnaryOp", "-", "LayerRef", value.value, value.offset, value.end_offset)
        else:
            axis = ("LayerRef", value.value)
        axes.append((*axis, start.offset, end))
    if j >= len(tokens) or tokens[j].type not in (T.NEWLINE, T.EOF) and tokens[j].raw not in (")", "}"):
        return None
    # A grouping around the operation can move its start; BY owns the same range in either form.
    return by.offset, ("DRCOp", "shift", layer.value, layer.offset, layer.end_offset, by.offset, end, tuple(axes))


def actual(n, native):
    get = (lambda v,k: v.get(k)) if native else (lambda v,k: getattr(v,k,None))
    kind = (lambda v: v.get("type") if isinstance(v,dict) else None) if native else (lambda v: type(v).__name__)
    def offsets(v):
        span = get(v,"span") if native else v
        return get(span,"start_offset"), get(span,"end_offset")
    ops, mods = get(n,"operands"), get(n,"modifiers")
    if len(ops)!=1 or kind(ops[0])!="LayerRef" or len(mods)!=1 or kind(mods[0])!="GeometryOption" or get(mods[0],"kind")!="BY":
        return None
    axes = []
    for v in get(mods[0],"arguments"):
        if kind(v)=="UnaryOp":
            arg = get(v,"operand")
            fields = (kind(v),get(v,"op"),kind(arg),get(arg,"name"),*offsets(arg))
        elif kind(v) in ("LayerRef","NumberLiteral"):
            fields = (kind(v),get(v,"name" if kind(v)=="LayerRef" else "value"))
        else:
            return None
        axes.append((*fields,*offsets(v)))
    return ("DRCOp","shift",get(ops[0],"name"),*offsets(ops[0]),*offsets(mods[0]),tuple(axes))


def expected_rotation(tokens, i, T):
    j=i+1
    if j>=len(tokens):
        return None
    layer=tokens[j]
    if layer.raw=="(":
        depth=1
        j+=1
        while j<len(tokens) and depth:
            if tokens[j].raw in {"{","}"} or tokens[j].type in (T.EOF,T.PREPROCESSOR):
                return None
            depth+=(tokens[j].raw=="(")-(tokens[j].raw==")")
            j+=1
    elif layer.type==T.IDENT:
        j+=1
    else:
        return None
    layer_end=tokens[j-1].end_offset
    if j+1>=len(tokens) or tokens[j].type!=T.IDENT or tokens[j].value!="BY":
        return None
    j+=1
    start=tokens[j].offset
    sign=tokens[j].raw
    j+=sign in ("-","+")
    if j+1>=len(tokens) or tokens[j].type!=T.NUMBER:
        return None
    number=tokens[j]
    if tokens[j+1].type not in (T.NEWLINE,T.EOF) and tokens[j+1].raw not in (")","}"):
        return None
    return start, ("DRCOp","rotation",layer.offset,layer_end,start,number.end_offset,
                   -number.value if sign=="-" else number.value)


def actual_rotation(n, native):
    ops,mods=(n["operands"],n["modifiers"]) if native else (n.operands,n.modifiers)
    if len(ops)!=1 or len(mods)!=1 or not isinstance(mods[0],(list,tuple)) or mods[0][0]!="BY":
        return None
    val=mods[0][1]
    if native:
        if val.get("type")!="NumberLiteral":
            return None
        ls,vs=ops[0]["span"],val["span"]
        return ("DRCOp","rotation",ls["start_offset"],ls["end_offset"],vs["start_offset"],vs["end_offset"],val["value"])
    if type(val).__name__=="NumberLiteral":
        return ("DRCOp","rotation",ops[0].start_offset,ops[0].end_offset,val.start_offset,val.end_offset,val.value)
