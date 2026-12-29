"""Independent expectations for complete, single-input copy assignments on one row."""

_MODES = {"REGION", "EDGE", "CENTERLINE", "TIE", "CLUSTER", "OUTER", "SELECT", "UNMERGED"}
_FLAGS = {"REGION": {"UNMERGED"}, "CENTERLINE": {"CLUSTER"}, "TIE": {"CENTER", "CLUSTER"},
          "CLUSTER": {"LAYERID"}, "SELECT": {"POLYGONS", "PATHS", "MULTIGONS"}}


def collect(out, row, tokens, end, T):
    if (len(row)<5 or row[0].type!=T.IDENT or row[1].raw!="=" or
            [t.value for t in row[2:4]]!=["DFM","COPY"] or not all(t.type==T.IDENT for t in row[2:5])):
        return
    while tokens[end].type==T.NEWLINE:
        end += 1
    if not (tokens[end].type in (T.EOF,T.PREPROCESSOR,T.RULE_COMMENT) or tokens[end].raw=="}" or
            end+1<len(tokens) and tokens[end+1].raw in {"=","{"}):
        return
    layer=row[4]
    if layer.value in _MODES | {"CELL","PREMERGE","UID","SNAP","STEP","TOLERANCE"}:
        return
    i, fields = 5, []
    if i<len(row) and row[i].type==T.IDENT and row[i].value in _MODES:
        a=i; mode=row[i].value; i+=1; children=[]
        while i<len(row) and row[i].type==T.IDENT and row[i].value in _FLAGS.get(mode,()):
            t=row[i]; i+=1
            children.append((t.value,t.offset,t.end_offset,()))
        fields.append((mode,row[a].offset,row[i-1].end_offset,tuple(children)))
    while i<len(row) and row[i].type==T.IDENT and row[i].value in {"PREMERGE","UID"}:
        t=row[i]; i+=1
        fields.append((t.value,t.offset,t.end_offset,()))
    if i==len(row):
        out[row[2].offset]=("DRCOp","dfm_copy",layer.raw.upper(),layer.offset,layer.end_offset,
                            tuple(fields),row[-1].end_offset)


def actual(n,native,end):
    def get(x,key):
        return x.get(key) if native else getattr(x,key,None)
    def kind(x):
        return get(x,"type") if native else type(x).__name__
    def span(x):
        site=x["span"] if native else x
        return get(site,"start_offset"),get(site,"end_offset")
    def option(x):
        if kind(x)=="GeometryOption":
            return (get(x,"kind"),*span(x),tuple(option(a) for a in get(x,"arguments")))
    operands=get(n,"operands")
    if get(n,"op")=="DFM COPY" and len(operands)==1 and kind(operands[0])=="LayerRef" and not get(n,"constraints"):
        return ("DRCOp","dfm_copy",get(operands[0],"name"),*span(operands[0]),
                tuple(option(m) for m in get(n,"modifiers")),end)
