"""Independent expectations for complete rectangle rows with simple source values."""

OPTIONS = {"BY", "ASPECT", "MEASURE", "ORTHOGONAL", "FIXED", "ABUT", "CORNER", "CENTERLINE"}
OPS = {"RECTANGLE", "NOT RECTANGLE", "ENCLOSE RECTANGLE", "NOT ENCLOSE RECTANGLE"}
CMPS = {"<", ">", "<=", ">=", "==", "!="}


def expected(row, T):
    words = [t.value for t in row]
    i, end = 0, len(row)

    def atom(layer=False):
        nonlocal i
        if i == end:
            return
        t = row[i]
        if t.type == T.IDENT and t.value not in OPTIONS | {"NOT", "RECTANGLE", "ENCLOSE", "ENCLOSURE"}:
            k = "LayerRef"
        elif not layer and t.type == T.NUMBER:
            k = "NumberLiteral"
        else:
            return
        i += 1
        return (k, t.value, t.offset, t.end_offset)

    def constraints():
        nonlocal i
        cs = []
        while i < end and words[i] in CMPS:
            op = row[i]
            i += 1
            value = atom()
            if not value:
                return
            cs.append((op.value, op.offset, value[-1], value))
        return tuple(cs)

    layer = atom(True) if words[0] not in {"RECTANGLE", "NOT", "ENCLOSE"} else None
    a = i
    if words[i:i+1] == ["NOT"]:
        i += 1
    if words[i:i+1] == ["ENCLOSE"]:
        i += 1
    if words[i:i+1] != ["RECTANGLE"]:
        return
    i += 1
    op = " ".join(words[a:i])
    layer = layer or atom(True)
    if not layer:
        return
    inputs = [layer]
    if "ENCLOSE" in op:
        for _ in range(2):
            value = atom()
            if not value:
                return
            inputs.append(value)
    first = constraints()
    if first is None:
        return
    fields = []
    while i < end:
        a, k = i, words[i]
        i += 1
        args = ()
        if k in ("BY", "ASPECT", "ABUT"):
            args = constraints()
            if not args:
                return
        elif k in ("MEASURE", "ORTHOGONAL"):
            tail = "EXTENTS" if k == "MEASURE" else "ONLY"
            if words[i:i+1] != [tail]:
                return
            i += 1
            k += " "+tail
        elif k in ("CENTERLINE", "CORNER"):
            value = atom()
            if value:
                args = (value,)
            elif k == "CORNER":
                return
        elif k != "FIXED":
            return
        fields.append((k,row[a].offset,row[i-1].end_offset,args))
    return ("DRCOp","rectangle",op,tuple(inputs),first,tuple(fields),row[-1].end_offset)


def actual(n,native,end):
    get = (lambda v,k: v.get(k)) if native else (lambda v,k: getattr(v,k,None))
    kind = (lambda v: v.get("type") if isinstance(v,dict) else None) if native else (lambda v: type(v).__name__)
    def span(v):
        site = get(v,"span") if native else v
        return get(site,"start_offset"), get(site,"end_offset")
    def value(v):
        k = kind(v)
        if k in ("LayerRef","NumberLiteral"):
            return (k,get(v,"name" if k=="LayerRef" else "value"),*span(v))
        if k=="Constraint":
            return (get(v,"op"),*span(v),value(get(v,"value")))
    if get(n,"op") not in OPS or not all(kind(m)=="GeometryOption" for m in get(n,"modifiers")):
        return
    fields = tuple((get(m,"kind"),*span(m),tuple(map(value,get(m,"arguments")))) for m in get(n,"modifiers"))
    return ("DRCOp","rectangle",get(n,"op"),tuple(map(value,get(n,"operands"))),
            tuple(map(value,get(n,"constraints"))),fields,end)
