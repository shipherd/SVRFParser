"""Source expectations for complete PATHCHK rows with simple flags and input layers."""

_FLAGS = {"POWER", "GROUND", "LABELED"}
_OPTIONS = {"PRINT", "NOFLOAT", "PORTS", "EXCLUDE", "BREAK", "BREAKNAME", "POWERNAME", "GROUNDNAME", "LABELNAME"}


def collect(out, line, tokens, end, T, commands):
    if not line:
        return
    start = 2 if len(line) > 2 and line[0].type == T.IDENT and line[1].raw in {"=", "{"} else 0
    if line[start].type != T.IDENT or line[start].value != "PATHCHK":
        return
    closed = line[-1].raw == "}"
    row = line[start:-1] if closed else line[start:]
    while tokens[end].type == T.NEWLINE:
        end += 1
    nxt = tokens[end]
    if not (closed or nxt.type in (T.EOF, T.PREPROCESSOR, T.RULE_COMMENT) or nxt.raw == "}" or
            end + 1 < len(tokens) and tokens[end+1].raw in {"=", "{"} or
            nxt.type == T.IDENT and nxt.value in commands - _OPTIONS):
        return
    i = 1
    def primitive():
        nonlocal i
        start = i
        neg = i < len(row) and row[i].raw == "!"
        i += int(neg)
        if i >= len(row) or row[i].type != T.IDENT or row[i].value not in _FLAGS:
            return
        flag = row[i]; i += 1
        return neg, flag.value, row[start].offset, flag.offset, flag.end_offset
    a = primitive()
    if not a:
        return
    op = b = layer = None
    if i < len(row) and row[i].raw in {"&&", "||"}:
        op = row[i].raw; i += 1; b = primitive()
        if not b:
            return
    if i < len(row) and row[i].type == T.IDENT and row[i].value not in _OPTIONS:
        t = row[i]; layer = t.value, t.offset, t.end_offset; i += 1
    opts = []
    while i < len(row):
        t = row[i]
        if t.type != T.IDENT or t.value not in {"NOFLOAT", "PORTS"}:
            return
        i += 1; kind = t.value
        if kind == "PORTS":
            if i >= len(row) or row[i].type != T.IDENT or row[i].value != "ALSO":
                return
            kind = "PORTS ALSO"; i += 1
        opts.append((kind, t.offset, row[i-1].end_offset))
    out[row[0].offset] = ("DRCOp", "path_check", a, op, b, layer, tuple(opts), row[-1].end_offset)


def actual(n, native, end):
    def get(v,k):
        return v.get(k) if native and isinstance(v,dict) else getattr(v,k,None)
    def kind(v):
        return get(v,"type") if native else type(v).__name__
    def site(v):
        pos = get(v,"span") if native else v
        return get(pos,"start_offset"),get(pos,"end_offset")
    def flag(v):
        neg = kind(v) == "UnaryOp" and get(v,"op") == "NOT"
        node = get(v,"operand") if neg else v
        if kind(node) == "LayerRef":
            return neg,get(node,"name"),site(v)[0],*site(node)
    args = get(n,"operands")
    if get(n,"op") != "PATHCHK" or len(args) not in {1,2} or get(n,"constraints"):
        return
    cond = args[0]
    if kind(cond) == "BinaryOp":
        a,op,b = flag(get(cond,"left")),get(cond,"op"),flag(get(cond,"right"))
    else:
        a,op,b = flag(cond),None,None
    layer = (get(args[1],"name"),*site(args[1])) if len(args)==2 and kind(args[1])=="LayerRef" else None
    opts = get(n,"modifiers")
    if any(kind(v)!="GeometryOption" or get(v,"arguments") for v in opts):
        return
    return ("DRCOp","path_check",a,op,b,layer,tuple((get(v,"kind"),*site(v)) for v in opts),end)
