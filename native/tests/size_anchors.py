"""Source expectations for complete single-line SIZEs with named layers and scalar arithmetic."""

FIELDS = {"BY","POLYGON","OVERLAP","ONLY","OVERUNDER","UNDEROVER","INSIDE","OUTSIDE","OF","STEP",
          "TRUNCATE","MAXANGLE","BEVEL","ALLOW"}


def expected(row, following, T):
    words = [t.value for t in row]
    if len(row)>128 or following.value in FIELDS or following.raw in {"+","-","*","/","%"}:
        return None
    i, layer, distance, opts = 0, None, None, []
    def name():
        nonlocal i
        if i < len(row) and row[i].type == T.IDENT and words[i] not in FIELDS:
            t = row[i]
            i += 1
            return "LayerRef",t.value,t.offset,t.end_offset

    def primary(depth):
        nonlocal i
        if i == len(row) or depth>24:
            return None
        start = i
        if row[i].raw == "(":
            i += 1
            value = scalar(depth+1)
            if not value or i==len(row) or row[i].raw!=")":
                return None
            i += 1
            return (*value[:-2],row[start].offset,row[i-1].end_offset)
        signed = i<len(row) and row[i].raw=="-"
        i += signed
        if i>=len(row):
            return None
        t = row[i]
        if t.type==T.NUMBER:
            val = "NumberLiteral", -t.value if signed else t.value
        elif t.type==T.IDENT and not signed and t.value not in FIELDS:
            val = "LayerRef", t.value
        else:
            return None
        i += 1
        return (*val,row[start].offset,row[i-1].end_offset)

    def product(depth):
        nonlocal i
        value = primary(depth)
        while value and i<len(row) and row[i].raw in {"*","/"}:
            op = row[i].raw
            i += 1
            right = primary(depth)
            if not right:
                return None
            value = ("BinaryOp",op,value,right,value[-2],right[-1])
        return value

    def scalar(depth=0):
        nonlocal i
        value = product(depth)
        while value and i<len(row) and row[i].raw in {"+","-"}:
            op = row[i].raw
            i += 1
            right = product(depth)
            if not right:
                return None
            value = ("BinaryOp",op,value,right,value[-2],right[-1])
        return value

    if words[0]!="SIZE":
        layer = name()
        if not layer or i==len(row) or words[i]!="SIZE":
            return None
    i += 1
    while i<len(row):
        k, start = words[i], row[i].offset
        if k=="BY" and words[i+1:i+2]!=["POLYGON"]:
            i += 1
            if distance or not (distance := scalar()):
                return None
        elif k in ("OVERUNDER","UNDEROVER"):
            opts.append(k)
            i += 1
        elif k in ("INSIDE","OUTSIDE") and words[i+1:i+2]==["OF"]:
            i += 2
            if not (region := name()):
                return None
            step = None
            if i<len(row) and words[i]=="STEP":
                i += 1
                if not (step := scalar()):
                    return None
            opts.append((k+" OF",start,row[i-1].end_offset,region,step))
        elif k in ("TRUNCATE","MAXANGLE","BEVEL"):
            i += 1
            if not (v := scalar()):
                return None
            opts.append((k,start,row[i-1].end_offset,v))
        elif i+1<len(row) and (k,row[i+1].raw.upper()) in {("OVERLAP","ONLY"),("BY","POLYGON"),("ALLOW","45")}:
            opts.append((k+" "+row[i+1].raw.upper(),start,row[i+1].end_offset))
            i += 2
        elif layer or not (layer := name()):
            return None
    if layer and distance:
        return ("DRCOp","size",layer,distance,tuple(opts),row[-1].end_offset)


def actual(n,native,end):
    get = (lambda v,k: v.get(k)) if native else (lambda v,k: getattr(v,k,None))
    kind = (lambda v: v.get("type") if isinstance(v,dict) else None) if native else (lambda v: type(v).__name__)
    def span(v):
        site = get(v,"span") if native else v
        return get(site,"start_offset"),get(site,"end_offset")
    def atom(v, depth=0):
        k = kind(v)
        if k in ("LayerRef","NumberLiteral"):
            return (k,get(v,"name" if k=="LayerRef" else "value"),*span(v))
        if k=="BinaryOp" and depth<128:
            return (k,get(v,"op"),atom(get(v,"left"),depth+1),atom(get(v,"right"),depth+1),*span(v))
    args,mods = get(n,"operands"),get(n,"modifiers")
    if get(n,"op")!="SIZE" or len(args)!=1 or not mods or not isinstance(mods[0],(list,tuple)) or mods[0][0]!="BY":
        return None
    opts = []
    for m in mods[1:]:
        if isinstance(m,str):
            opts.append(m)
        elif kind(m)=="SizeRestriction":
            opts.append((get(m,"kind"),*span(m),atom(get(m,"layer")),atom(get(m,"step"))))
        elif kind(m)=="GeometryOption":
            opts.append((get(m,"kind"),*span(m),*map(atom,get(m,"arguments"))))
        else:
            return None
    return ("DRCOp","size",atom(args[0]),atom(mods[0][1]),tuple(opts),end)
