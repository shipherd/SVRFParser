"""Read simple edge-selected operands and their first bound directly from source tokens."""

HEADS = {"INT", "INTERNAL", "EXT", "EXTERNAL", "ENC", "ENCLOSURE"}
COMPARISONS = {"<", "<=", ">", ">=", "==", "!="}


def expected(row, T):
    fields, i, selected = [], 1, 0
    while len(fields) < 2 and i < len(row):
        start = i
        delim = row[i].raw
        mode = {"[": "positive", "(": "negative"}.get(delim)
        i += mode is not None
        if i >= len(row) or row[i].type != T.IDENT:
            break
        name = row[i]
        i += 1
        if mode:
            if i >= len(row) or row[i].raw != ("]" if delim == "[" else ")"):
                return None
            i += 1
            selected += 1
        fields.append((mode, row[start].offset, row[i-1].end_offset, name.value, name.offset, name.end_offset))
    if selected != 1 or i+1 >= len(row) or row[i].raw not in COMPARISONS:
        return None
    op, bound = row[i:i+2]
    if bound.type not in (T.IDENT, T.NUMBER):
        return None
    if i+2 < len(row) and row[i+2].value not in COMPARISONS | {
            "ABUT", "ACUTE", "CONNECTED", "MEASURE", "NOT", "OPPOSITE", "PARALLEL", "PROJECTING", "REGION", "SINGULAR"}:
        return None
    kind = "LayerRef" if bound.type == T.IDENT else "NumberLiteral"
    return ("DRCOp", "edge_outputs", row[0].value[:3], tuple(fields), op.raw, op.offset, bound.end_offset,
            kind, bound.value, bound.offset, bound.end_offset)


def actual(n, native):
    get = (lambda v,k: v.get(k)) if native else (lambda v,k: getattr(v,k,None))
    kind = (lambda v: v.get("type") if isinstance(v,dict) else None) if native else (lambda v: type(v).__name__)
    def offsets(v):
        site = v["span"] if native else v
        return get(site,"start_offset"), get(site,"end_offset")
    fields = []
    for arg in get(n,"operands"):
        selected = kind(arg)=="EdgeDirectedLayer"
        v = get(arg,"layer") if selected else arg
        if kind(v)!="LayerRef":
            return None
        fields.append((get(arg,"mode") if selected else None, *offsets(arg), get(v,"name"), *offsets(v)))
    cs = get(n,"constraints")
    if not cs:
        return None
    op, bound = cs[0], get(cs[0],"value")
    k = kind(bound)
    if k not in ("LayerRef", "NumberLiteral"):
        return None
    return ("DRCOp","edge_outputs",get(n,"op"),tuple(fields),get(op,"op"),*offsets(op),
            k,get(bound,"name" if k=="LayerRef" else "value"),*offsets(bound))
