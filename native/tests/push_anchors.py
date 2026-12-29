"""Independently check prefix PUSH input extents, simple layer values and option ownership."""

FLAGS = {"LIGHT", "MEDIUM", "NOHCELLS"}
FIELDS = FLAGS | {"LOCATE"}


def collect(rows, line, tokens, end, T):
    a = 2 if len(line)>2 and line[1].raw in {"=", "{"} else 0
    if a>=len(line) or line[a].type!=T.IDENT or line[a].value!="PUSH":
        return
    start = end-len(line)+a

    def next_word(i):
        while i<len(tokens) and tokens[i].type==T.NEWLINE:
            i+=1
        return i

    def layer(i):
        t=tokens[i]
        if t.raw=="(":
            depth=1
            for j in range(i+1,len(tokens)):
                u=tokens[j]
                if u.type==T.SYMBOL:
                    if u.raw=="(": depth+=1
                    if u.raw==")": depth-=1
                    if u.raw in {"{","}"}: break
                    if not depth: return ("group",None,t.offset,u.end_offset),j+1
            return None,i
        if t.raw=="$":
            i+=1
            if i>=len(tokens) or tokens[i].type!=T.IDENT: return None,i
            kind,value="LayerRef","$"+tokens[i].value
        elif t.type in {T.IDENT,T.NUMBER,T.STRING}:
            kind,value={T.IDENT:"LayerRef",T.NUMBER:"NumberLiteral",T.STRING:"StringLiteral"}[t.type],t.value
        else:
            return None,i
        while i+2<len(tokens) and tokens[i+1].raw in {":","::"} and tokens[i+2].type in {T.IDENT,T.NUMBER,T.STRING}:
            value=str(value)+tokens[i+1].raw+str(tokens[i+2].value)
            i+=2
            kind="LayerRef"
        return (kind,value,t.offset,tokens[i].end_offset),i+1

    cursor=start+1
    options=[]
    src=None
    while (i:=next_word(cursor))<len(tokens):
        t=tokens[i]
        k=t.value if t.type==T.IDENT else None
        if (i+1<len(tokens) and tokens[i+1].raw in {"=","{"}) or k=="CELL":
            break
        if k in FIELDS and not (i+1<len(tokens) and tokens[i+1].raw in {":","::"}):
            cursor=i+1
            if k=="LOCATE":
                j=next_word(cursor)
                if j>=len(tokens): return
                target,cursor=layer(j)
                if target is None: return
                options.append((k,t.offset,target[3],target))
            else:
                options.append(k)
        elif src is None:
            src,cursor=layer(i)
            if src is None: return
        else:
            if i==cursor and t.type not in {T.EOF,T.RULE_COMMENT,T.PREPROCESSOR} and t.raw!="}": return
            break
    if src is not None:
        rows[line[a].offset]=("DRCOp" if options else "UnaryOp","push",tokens[cursor-1].end_offset,src,tuple(options))


def actual(node, native, end, expected):
    def get(v,k):
        return v[k] if native else getattr(v,k)
    def kind(v):
        return v.get("type") if native else type(v).__name__
    def span(v):
        s=v["span"] if native else v
        return get(s,"start_offset"),get(s,"end_offset")
    def layer(v,want):
        k=kind(v)
        if want[0]=="group": return ("group",None,*span(v))
        value=get(v,"name") if k=="LayerRef" else get(v,"value") if k in {"NumberLiteral","StringLiteral"} else None
        return (k,value,*span(v))
    tag=kind(node)
    if get(node,"op")!="PUSH" or tag!=expected[0]: return None
    if tag=="UnaryOp":
        src,mods=get(node,"operand"),[]
    else:
        inputs,mods=get(node,"operands"),get(node,"modifiers")
        if len(inputs)!=1 or get(node,"constraints"): return None
        src=inputs[0]
    if len(mods)!=len(expected[4]): return None
    options=[]
    for opt,want in zip(mods,expected[4]):
        if isinstance(opt,str):
            options.append(opt)
        elif kind(opt)=="GeometryOption" and not isinstance(want,str) and len(get(opt,"arguments"))==1:
            options.append((get(opt,"kind"),*span(opt),layer(get(opt,"arguments")[0],want[3])))
        else: return None
    return (tag,"push",end,layer(src,expected[3]),tuple(options))
