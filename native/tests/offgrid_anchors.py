"""Source expectations for complete, single-line OFFGRID checks, not a general SVRF parser."""


_OPTIONS = {"INSIDE", "CENTERS", "REGION", "HINT", "EDGE", "OFFSET"}


def collect(out, line, T):
    if not line:
        return
    start = 2 if len(line)>2 and line[1].raw in {"=", "{"} else 0
    if line[start].type!=T.IDENT or line[start].value!="OFFGRID":
        return
    row = line[start:-1] if line[-1].raw=="}" else line[start:]
    if len(row)<4 or row[1].value=="DIRECTIONAL":
        return
    i = 1

    def take_word(k):
        nonlocal i
        if i<len(row) and row[i].type==T.IDENT and row[i].value==k:
            i+=1
            return True
        return False

    def atom():
        nonlocal i
        if i>=len(row):
            raise ValueError
        t=row[i]
        if t.raw=="$" and i+1<len(row) and row[i+1].type==T.IDENT:
            i+=2
            return "LayerRef",t.offset,row[i-1].end_offset,"$"+row[i-1].raw.upper()
        if t.type not in (T.NUMBER,T.IDENT):
            raise ValueError
        i+=1
        return ("NumberLiteral",t.offset,t.end_offset,t.value) if t.type==T.NUMBER else ("LayerRef",t.offset,t.end_offset,t.raw.upper())

    def scalar():
        nonlocal i
        a=i
        parens=i<len(row) and row[i].raw=="("
        i+=int(parens)
        x=atom()
        if i<len(row) and row[i].raw in {"+","-","*","/"}:
            op=row[i].raw; i+=1
            y=atom()
            x="BinaryOp",x[1],y[2],op,x,y
        if parens:
            if i==len(row) or row[i].raw!=")":
                raise ValueError
            x=x[0],row[a].offset,row[i].end_offset,*x[3:]
            i+=1
        return x

    if row[i].raw=="(":
        depth=1; i+=1
        while i<len(row) and depth:
            depth+=(row[i].raw=="(")-(row[i].raw==")"); i+=1
        if depth:
            return
        layer=None,row[1].offset,row[i-1].end_offset
    elif row[i].type==T.IDENT:
        layer=row[i].raw.upper(),row[i].offset,row[i].end_offset; i+=1
    else:
        return
    options=[]
    try:
        axes=[scalar()]
        if i<len(row) and row[i].value not in _OPTIONS:
            axes.append(scalar())
        while i<len(row):
            a=i; key=row[i].value; args=[]
            if take_word("INSIDE"):
                if not take_word("OF") or not take_word("LAYER") or i==len(row) or row[i].type!=T.IDENT:
                    return
                args.append(atom()); key="INSIDE OF LAYER"
                if take_word("ABSOLUTE") or take_word("RELATIVE"):
                    t=row[i-1]; args.append(("GeometryOption",t.offset,t.end_offset,t.value,()))
            elif take_word("REGION"):
                if i<len(row) and row[i].value not in _OPTIONS:
                    args.append(scalar())
            elif take_word("OFFSET"):
                args=[scalar(),scalar()]
            elif not (take_word("CENTERS") or take_word("HINT") or take_word("EDGE")):
                return
            options.append(("GeometryOption",row[a].offset,row[i-1].end_offset,key,tuple(args)))
    except ValueError:
        return
    # Only anchor complete source fields. The operation may continue on another line.
    if options:
        out[row[0].offset]=("DRCOp","offgrid",layer,tuple(axes),tuple(options))


def actual(n,native,expected):
    def get(x,k):
        return x.get(k) if native else getattr(x,k)
    def span(x):
        site=get(x,"span") if native else x
        return get(site,"start_offset"),get(site,"end_offset")
    def observe(x):
        k=get(x,"type") if native else type(x).__name__
        if k in {"LayerRef","NumberLiteral"}:
            return k,*span(x),get(x,"name" if k=="LayerRef" else "value")
        if k=="BinaryOp":
            return k,*span(x),get(x,"op"),observe(get(x,"left")),observe(get(x,"right"))
        if k=="GeometryOption":
            return k,*span(x),get(x,"kind"),tuple(map(observe,get(x,"arguments")))
        return None
    args=get(n,"operands")
    if get(n,"op")!="OFFGRID" or not args or get(n,"constraints"):
        return None
    layer=args[0]
    name=None
    if expected[2][0] is not None:
        if (get(layer,"type") if native else type(layer).__name__)!="LayerRef":
            return None
        name=get(layer,"name")
    ms=get(n,"modifiers")
    return ("DRCOp","offgrid",(name,*span(layer)),tuple(map(observe,args[1:])),
            tuple(map(observe,ms[:len(expected[4])])))
