"""Independent anchors for grid headers followed by consecutive physical direction rows."""

_DIR = {"LEFT", "RIGHT", "TOP", "BOTTOM"}
_FACE = {"FACE", "NOFACE"}


def _header(line,T):
    j = 2 if len(line)>2 and line[1].raw=="=" else 0
    if len(line)<j+7 or [t.value for t in line[j:j+2]]!=["OFFGRID","DIRECTIONAL"]:
        return None
    start = line[j].offset
    fields = []
    i = j+2
    for which in range(2):
        if which:
            if [t.value for t in line[i:i+3]]!=["INSIDE","OF","LAYER"]:
                return None
            i+=3
        if i>=len(line):
            return None
        t=line[i]; i+=1
        if t.raw=="(":
            depth=1
            while depth and i<len(line):
                depth+=int(line[i].raw=="(")-int(line[i].raw==")"); i+=1
            if depth:
                return None
            fields.append((None,t.offset,line[i-1].end_offset,None))
        elif t.type in (T.IDENT,T.STRING):
            fields.append(("LayerRef" if t.type==T.IDENT else "StringLiteral",t.offset,t.end_offset,
                           t.raw.upper() if t.type==T.IDENT else t.value))
        else:
            return None
    tail=line[i:]
    if tail and [t.value for t in tail]!=["EDGE"]:
        return None
    edge=tuple(("EDGE",t.offset,t.end_offset,()) for t in tail)
    return start,(line[0].raw.upper() if j else None,tuple(fields),edge)


def _row(items,T):
    if len(items)<3 or items[0].value not in _DIR:
        return None
    i=1
    def atom():
        nonlocal i
        t=items[i]; i+=1
        if t.type==T.NUMBER:
            return "NumberLiteral",t.offset,t.end_offset,t.value
        if t.type==T.IDENT and t.value not in _DIR|_FACE:
            return "LayerRef",t.offset,t.end_offset,t.raw.upper()
        raise ValueError
    try:
        first=atom()
        if items[i].raw in {"+","-","*","/"}:
            op=items[i].raw; i+=1; second=atom()
            first="BinaryOp",first[1],second[2],op,first,second
        args=[first,atom()]
        if i<len(items) and items[i].value in _FACE:
            f=items[i]; args.append((f.value,f.offset,f.end_offset,())); i+=1
    except (IndexError,ValueError):
        return None
    if i==len(items):
        return items[0].value,items[0].offset,items[-1].end_offset,tuple(args)


def collect(out,line,tokens,end,recent,T):
    if not line:
        return
    if line[0].value=="#ENDIF" and len(recent)>=4:
        ctrl,a,other,b=list(recent)[-4:]
        if ctrl[0].value not in {"#IFDEF","#IFNDEF","#IFDEF_EXP"} or other[0].value!="#ELSE":
            return
        a,b=_header(a,T),_header(b,T)
        if not a or not b:
            return
        tag,key,h="GridDirectionChoice",ctrl[0].offset,(a[1],b[1])
    else:
        a=_header(line,T)
        if not a:
            return
        tag,key,h="DRCOp",a[0],a[1][1:]
    rows=[]; j=end
    while j<len(tokens):
        while j<len(tokens) and tokens[j].type==T.NEWLINE:
            j+=1
        if j>=len(tokens) or tokens[j].value not in _DIR:
            break
        start=j
        while tokens[j].type not in (T.NEWLINE,T.EOF) and tokens[j].raw!="}":
            j+=1
        row=_row(tokens[start:j],T)
        if not row:
            return
        rows.append(row)
    if rows:
        out[key]=(tag,"directional",h,tuple(rows))


def actual(n,native,expected):
    def get(v,k):
        return v.get(k) if native else getattr(v,k,None)
    def typ(v):
        return v.get("type") if native else type(v).__name__
    def span(v):
        s=get(v,"span") if native else v
        return get(s,"start_offset"),get(s,"end_offset")
    def observe(v):
        k=typ(v)
        if k=="BinaryOp":
            return k,*span(v),get(v,"op"),observe(get(v,"left")),observe(get(v,"right"))
        if k=="GeometryOption":
            return get(v,"kind"),*span(v),tuple(map(observe,get(v,"arguments")))
        return k,*span(v),get(v,"name" if k=="LayerRef" else "value")
    def hdr(v,h,common):
        if typ(v)!="DRCOp" or get(v,"op")!="OFFGRID DIRECTIONAL" or get(v,"constraints"):
            return None
        layers=get(v,"operands")
        if len(layers)!=len(h[0]):
            return None
        return (tuple(observe(x) if e[0] is not None else (None,*span(x),None) for x,e in zip(layers,h[0])),
                tuple(map(observe,get(v,"modifiers") if common else get(v,"modifiers")[:len(h[1])])))
    tag,_,h,rows=expected
    if tag=="GridDirectionChoice":
        hs=[]
        for side,ref in zip(("then_body","else_body"),h):
            arm=get(n,side)
            if len(arm)!=1:
                return None
            v=arm[0]; name=None
            if typ(v)=="LayerAssignment":
                name,v=get(v,"name"),get(v,"expression")
            got=hdr(v,ref[1:],True)
            if not got:
                return None
            hs.append((name,*got))
        header,fields=tuple(hs),get(n,"rows")
    else:
        header=hdr(n,h,False); fields=get(n,"modifiers")[len(h[1]):]
    return tag,"directional",header,tuple(map(observe,fields[:len(rows)]))
