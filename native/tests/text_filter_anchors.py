"""Source expectations for simple text filters, including nested infix selections."""

OPS = {"WITH TEXT", "NOT WITH TEXT"}
_FIELDS = {"PRIMARY", "DEPTH", "CASE", "UNIQUE", "INSIDE"}
_INFIX = {"AND", "OR", "XOR", "NOT", "INSIDE", "OUTSIDE", "INTERACT", "WITH"}


def _value(t, T, layer):
    if t.type == T.STRING:
        return ("StringLiteral", t.value, t.offset, t.end_offset)
    if t.type == T.IDENT:
        return ("LayerRef", t.raw.upper() if layer else t.raw, t.offset, t.end_offset)
    if t.type == T.NUMBER:
        return ("NumberLiteral", t.value, t.offset, t.end_offset)


def _expected(row, i, following, second, T):
    def ident(j, words):
        return 0 <= j < len(row) and row[j].type == T.IDENT and row[j].value in words
    neg = ident(i-1, {"NOT"})
    j, k = i-1-int(neg), i+2
    if k >= len(row):
        return
    if j < 0 or row[j].raw in {"(", "{", "="}:
        primary = _value(row[k],T,True)
        k += 1
    elif row[j].raw == ")":
        depth, end = 1, j
        while depth and j>0:
            j -= 1
            depth += (row[j].raw == ")") - (row[j].raw == "(")
        if depth or not any(t.value=="WITH" for t in row[j:end]):
            return
        primary = ("selection", None, row[j].offset, row[end].end_offset)
    else:
        if ident(j, {"DRC"} | _INFIX):
            return
        primary = _value(row[j], T, True)
    if not primary or k >= len(row):
        return
    t = row[k]
    end = k
    while (end < len(row) and (row[end].type in (T.IDENT,T.NUMBER) or row[end].raw=="?")
           and (end==k or row[end].offset==row[end-1].end_offset)):
        end += 1
    if any("?" in part.raw for part in row[k:end]):
        name = ("StringLiteral", "".join(s.raw for s in row[k:end]), t.offset, row[end-1].end_offset)
        k = end
    else:
        name = _value(t, T, False)
        k += 1
    if not name:
        return
    args, fields = [primary, name], []
    if k < len(row) and not ident(k, _FIELDS | _INFIX):
        layer = _value(row[k],T,True)
        if layer:
            args.append(layer)
            k += 1
    while k<len(row):
        a = k
        if ident(k,{"PRIMARY"}) and ident(k+1,{"ONLY"}) or ident(k,{"CASE"}) and ident(k+1,{"SENSITIVE"}):
            k += 2
        elif ident(k,{"UNIQUE"}):
            k += 1
        else:
            break
        fields.append((" ".join(t.value for t in row[a:k]), row[a].offset, row[k-1].end_offset))
    if k<len(row) and row[k].raw not in {")","}"} and not ident(k,_INFIX-_FIELDS):
        return
    if k==len(row) and following.type==T.IDENT and following.value in _FIELDS:
        return  # This field spans rows; do not grade a partial selection.
    if (k==len(row) and len(args)==2 and not fields and following.type not in (T.EOF,T.PREPROCESSOR,T.RULE_COMMENT)
            and following.raw!="}" and not (second and second.raw in {"=", "{"})):
        return  # The next line could supply the optional text layer.
    return name[2], ("DRCOp","text_filter","NOT WITH TEXT" if neg else "WITH TEXT",tuple(args),tuple(fields))


def collect(out, row, following, second, T):
    for i in range(len(row)-1):
        if row[i].type==T.IDENT and row[i].value=="WITH" and row[i+1].type==T.IDENT and row[i+1].value=="TEXT":
            result = _expected(row,i,following,second,T)
            if result is not None:
                out[result[0]] = result[1]


def actual(node, native):
    def get(n,k):
        return n.get(k) if native else getattr(n,k,None)
    def span(n):
        site = n["span"] if native else n
        return get(site,"start_offset"), get(site,"end_offset")
    args, fields = [], []
    for v in get(node,"operands"):
        typ = v["type"] if native else type(v).__name__
        val = get(v,"name") if typ=="LayerRef" else get(v,"value")
        if typ=="DRCOp" and get(v,"op") in OPS:
            typ, val = "selection", None
        args.append((typ,val,*span(v)))
    for f in get(node,"modifiers"):
        if not (isinstance(f,dict) if native else hasattr(f,"kind")) or get(f,"arguments"):
            return
        fields.append((get(f,"kind"), *span(f)))
    return ("DRCOp", "text_filter", get(node,"op"), tuple(args), tuple(fields)) if len(args)>=2 else None
