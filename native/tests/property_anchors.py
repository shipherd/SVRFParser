"""Simple assignment headers and their first complete property definition, read from input tokens."""

_FLAGS = set("ABUT OVERLAP INTERSECTING NODAL NOMULTI MULTI PRESERVE GLOBALXY DBU NOPUSH "
             "UNMERGED SINGULAR EXACT REGION FULLMATCH NOPSEUDO CORNER CONNECTED".split())
_OTHER = set("MERGE NET SELECT SINGLETON SPLIT INSIDE ACCUMULATE BY NOHIER NOT".split())
_MERGE_FLAGS = {"ABUT","MULTI","NOMULTI","EXACT"}
_VARIANTS = {"MERGE": ("property_merge_head",_MERGE_FLAGS),
             "SINGLETON": ("property_singleton_head",{"CORNER","GLOBALXY","DBU"}),
             "NET": ("property_net_head",set())}
TAGS = {"property_head","property_merge_head","property_singleton_head","property_net_head","property_net_empty","text_mapping"}


def layer_token(t,T):
    kind={T.IDENT:"LayerRef",T.STRING:"StringLiteral",T.NUMBER:"NumberLiteral"}.get(t.type)
    if kind:
        return kind,t.raw.upper() if t.type==T.IDENT else t.value,t.offset,t.end_offset


def text_mapping(out,row,T):
    end=len(row)
    if row[1].raw=="{":
        if row[-1].raw!="}": return
        end-=1
    if end<8: return
    layer=layer_token(row[4],T)
    if layer is None: return
    i=5; flags=[]
    if [t.value for t in row[i:i+2]]==["PRIMARY","ONLY"]:
        flags.append(("PRIMARY ONLY",row[i].offset,row[i+1].end_offset))
        i+=2
    if i+2>=end or row[i].value!="PROPERTY": return
    prop=row[i]; i+=1; first=row[i]
    mode=first.value
    if mode=="INVALID" and row[i+1].value=="NUMBER":
        mode="INVALID NUMBER"; i+=1
    if mode not in {"STRING","NUMBER","INVALID NUMBER"} or i+2!=end: return
    label=row[i+1]
    if label.type not in {T.IDENT,T.STRING}: return
    out[row[2].offset]=("DRCOp","text_mapping",(layer,),tuple(flags),prop.offset,label.end_offset,
                        mode,first.offset,row[i].end_offset,label.value if label.type==T.STRING else label.raw,
                        label.offset,label.end_offset,row[2].offset,label.end_offset)


def collect(out,row,tokens,end,T,commands):
    if (len(row)<4 or row[0].type!=T.IDENT or row[1].raw not in {"=","{"} or
            row[2].type!=T.IDENT or row[2].value!="DFM" or row[3].type!=T.IDENT):
        return
    if row[3].value=="TEXT":
        return text_mapping(out,row,T)
    if row[3].value!="PROPERTY" or row[1].raw!="=": return
    first=end-len(row)+4
    limit=min(first+256,len(tokens))
    def next_token(i):
        while i<limit and tokens[i].type==T.NEWLINE:
            i+=1
        return i
    i=next_token(first)
    tag,allowed="property_head",_FLAGS
    if i+1<limit and tokens[i].type==T.IDENT and tokens[i].value in _VARIANTS and tokens[i+1].raw not in {":","::","=","{"}:
        tag,allowed=_VARIANTS[tokens[i].value]
        if tag=="property_net_head":
            limit=len(tokens)
        i=next_token(i+1)
    layers,flags=[],[]
    while i<limit and tokens[i].raw!="[":
        t=tokens[i]
        if tag=="property_net_head" and layers and (t.type in {T.EOF,T.PREPROCESSOR} or t.raw=="}" or
                i+1<limit and tokens[i+1].raw in {"=","{"}):
            out[row[2].offset]=("DRCOp","property_net_empty",tuple(layers),row[2].offset,layers[-1][-1])
            return
        i=next_token(i+1)
        if t.type==T.IDENT and t.value in allowed:
            k=t.value
            last=t
            if k=="ABUT":
                if i>=limit or tokens[i].value!="ALSO": return
                last=tokens[i]; i=next_token(i+1); k="ABUT ALSO"
            flags.append((k,t.offset,last.end_offset))
        elif (not flags and t.type in {T.IDENT,T.STRING,T.NUMBER}
              and (t.type!=T.IDENT or t.value not in commands and t.value not in _OTHER)):
            layers.append(layer_token(t,T))
        else: return
    if not layers or i>=limit: return
    start=tokens[i].offset
    a=next_token(i+1)
    if a>=limit: return
    t=tokens[a]; j=a+1
    if t.raw=="+" and j<limit and t.end_offset==tokens[j].offset and tokens[j].type==T.IDENT:
        j+=1
    elif t.type not in {T.IDENT,T.NUMBER,T.STRING} and t.raw!="-": return
    name=t.value if t.type==T.STRING else "".join(k.raw for k in tokens[a:j])
    eq=next_token(j)
    if eq>=limit or tokens[eq].raw!="=": return
    a_rhs=next_token(eq+1)
    i=a_rhs
    depth=0; ternary=False; last=None
    while i<limit:
        tok=tokens[i]
        if tok.raw=="]": break
        if tok.raw in {"[","{","}"} or tok.type in {T.EOF,T.PREPROCESSOR,T.RULE_COMMENT}: return
        if tok.raw=="(":
            depth+=1
        elif tok.raw==")":
            depth-=1
            if depth<0: return
        elif tok.raw=="?" and not depth: ternary=True
        last=tok
        i=next_token(i+1)
    if last is not None and not depth and i<limit:
        if not ternary and tokens[a_rhs].raw=="(": ternary=None  # The root operator can be inside outer parentheses.
        out[row[2].offset]=("DRCOp",tag,tuple(layers),tuple(flags),start,name,t.offset,
                             tokens[j-1].end_offset,tokens[a_rhs].offset,last.end_offset,ternary)


def actual(n,native,expected):
    def get(v,k):
        return (v.get(k) if isinstance(v,dict) else None) if native else getattr(v,k,None)
    def kind(v):
        return get(v,"type") if native else type(v).__name__
    def span(v):
        site=v["span"] if native else v
        return get(site,"start_offset"),get(site,"end_offset")
    tag=expected[1]
    if get(n,"op")!={"text_mapping":"DFM TEXT","property_head":"DFM PROPERTY","property_merge_head":"DFM PROPERTY MERGE",
                     "property_singleton_head":"DFM PROPERTY SINGLETON","property_net_head":"DFM PROPERTY NET",
                     "property_net_empty":"DFM PROPERTY NET"}[tag] or get(n,"constraints"): return None
    layers,flags=[],[]
    for x in get(n,"operands"):
        k=kind(x)
        if k not in {"LayerRef","StringLiteral","NumberLiteral"}: return None
        layers.append((k,get(x,"name" if k=="LayerRef" else "value"),*span(x)))
    fields=get(n,"modifiers")
    if tag=="property_net_empty":
        return None if fields else ("DRCOp",tag,tuple(layers),*span(n))
    if tag=="text_mapping":
        if len(fields) not in {1,2}: return None
        f=fields[-1]
        if kind(f)!="GeometryOption" or get(f,"kind")!="PROPERTY" or len(get(f,"arguments"))!=2: return None
        typ,name=get(f,"arguments")
        if kind(typ)!="GeometryOption" or get(typ,"arguments") or kind(name)!="StringLiteral": return None
        if len(fields)==2:
            flag=fields[0]
            if kind(flag)!="GeometryOption" or get(flag,"arguments"): return None
            flags.append((get(flag,"kind"),*span(flag)))
        return ("DRCOp",tag,tuple(layers),tuple(flags),*span(f),get(typ,"kind"),*span(typ),get(name,"value"),*span(name),*span(n))
    for f in fields:
        if kind(f)=="DfmPropertyDefinition":
            name,expr=get(f,"name"),get(f,"expression")
            if kind(name)!="StringLiteral": return None
            return ("DRCOp",tag,tuple(layers),tuple(flags),span(f)[0],get(name,"value"),*span(name),
                    *span(expr),None if expected[-1] is None else get(expr,"op")=="?:")
        if kind(f)!="GeometryOption" or get(f,"arguments"): return None
        flags.append((get(f,"kind"),*span(f)))
