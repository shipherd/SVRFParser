"""Independent source checks for complete, simple voltage checks and report destinations."""

import re

PARAM_FIELDS = ("net_layer", "min_property", "min_default", "max_property", "max_default", "sync_property")


def _head(row):
    return len(row) >= 2 and row[0].raw.upper() == "DFM" and row[1].raw.upper() == "DV"


def voltage_anchor(line, previous, T):
    def rhs(row):
        return row[2:] if len(row) >= 2 and row[1].raw == "=" else row

    row = rhs(line)
    if _head(row):
        owner = row
    elif row and row[0].raw.upper() == "DVPARAMS" and _head(rhs(previous)):
        owner = rhs(previous)
        if any(t.raw in {"}", "{"} or t.raw.upper() == "DVPARAMS" for t in owner):
            return None
    else:
        return None
    if len(owner) < 3:
        return None
    if owner[2].raw.upper() == "ANALYZE" and row is owner:
        i = 3
        inputs = []
        while i < len(row) and row[i].type in (T.IDENT, T.STRING) and row[i].raw.upper() != "RDB":
            t = row[i]; i += 1
            inputs.append(("StringLiteral" if t.type == T.STRING else "LayerRef", t.value, t.offset, t.end_offset))
        if not inputs or i+1 >= len(row) or row[i].raw.upper() != "RDB":
            return None
        start = i = i+1
        i += 1
        if row[start].type == T.STRING:
            filename = row[start].value
        else:
            while i < len(row) and row[i].offset == row[i-1].end_offset and row[i].raw != "}":
                i += 1
            filename = "".join(t.raw for t in row[start:i])
            if not re.fullmatch(r"[\w./$%-]+", filename, re.ASCII):
                return None
        if any(t.raw.upper() not in {"NOPSEUDO", "DVLAYER", "LOCALIZE", "OVERRIDE", "}"} for t in row[i:]):
            return None
        return owner[0].offset, ("DRCOp", "dv_report", tuple(inputs), filename, row[start].offset, row[i-1].end_offset)
    if owner[2].raw.upper() in {"ANALYZE", "OVERRIDE"}:
        return None
    parsed = params_row(row, T)
    if parsed is None:
        return None
    _, fields = parsed
    op = "DFM DV INTERACT" if owner[2].raw.upper() == "INTERACT" else "DFM DV"
    return owner[0].offset, ("DRCOp", "dv_params", op, *fields)


def params_row(row, T):
    hits = [i for i,t in enumerate(row) if t.raw.upper() == "DVPARAMS"]
    if len(hits) != 1:
        return None
    a, = hits
    i = a+1
    fields = []
    for role in ("layer", "property", "scalar", "property", "scalar", "property"):
        if i >= len(row):
            return None
        start = i
        sign = role == "scalar" and row[i].raw == "-"
        i += int(sign)
        if i >= len(row):
            return None
        t = row[i]; i += 1
        if role == "property" and t.type in (T.IDENT, T.STRING):
            kind, value = "StringLiteral", t.raw if t.type == T.IDENT else t.value
        elif role != "property" and t.type == T.NUMBER:
            kind, value = "NumberLiteral", -t.value if sign else t.value
        elif role != "property" and not sign and t.type in (T.IDENT, T.STRING):
            kind, value = ("LayerRef" if t.type == T.IDENT else "StringLiteral"), t.value
        else:
            return None
        fields.append((kind, value, row[start].offset, t.end_offset))
    bounds = []
    while i+1 < len(row) and row[i].raw in {">", ">=", "==", "<", "<="}:
        cmp, t = row[i:i+2]; i += 2
        if t.type not in (T.NUMBER, T.IDENT):
            return None
        bounds.append((cmp.raw, cmp.offset, t.end_offset,
                       ("NumberLiteral" if t.type == T.NUMBER else "LayerRef", t.value, t.offset, t.end_offset)))
    # A following option proves the voltage constraint ends here, rather than on the next line.
    if not bounds or i >= len(row) or row[i].raw.upper() not in {"ANNOTATE", "UNIDIRECTIONAL", "OVERRIDE", "MAXIMUM", "}"}:
        return None
    return i, (row[a].offset, row[i-1].end_offset, tuple(fields), tuple(bounds))


def voltage_choice(rows, end, T):
    if len(rows) != 5 or len(end) != 1:
        return None
    owner, guard, yes, otherwise, no = rows
    owner = owner[2:] if len(owner) > 2 and owner[1].raw == "=" else owner
    if (len(owner) < 3 or not _head(owner) or owner[2].raw.upper() in {"ANALYZE", "OVERRIDE"}
            or any(t.raw in {"{", "}"} or t.raw.upper() == "DVPARAMS" for t in owner)
            or len(guard) != 2 or guard[0].value not in {"#IFDEF", "#IFNDEF"} or guard[1].type != T.IDENT
            or len(otherwise) != 1 or otherwise[0].value != "#ELSE"):
        return None
    arms = []
    for row in (yes, no):
        parsed = params_row(row, T)
        if row[0].raw.upper() != "DVPARAMS" or parsed is None:
            return None
        i, fields = parsed
        opts = []
        while i < len(row):
            start = i
            key = row[i].raw.upper()
            i += 1
            args = ()
            if key == "ANNOTATE":
                if i < len(row) and row[i].raw.upper() == "NETS":
                    i += 1
                    key = "ANNOTATE NETS"
            elif key == "OVERRIDE" and i < len(row) and row[i].type == T.IDENT:
                t = row[i]; i += 1
                args = (("LayerRef", t.value, t.offset, t.end_offset),)
            elif key != "UNIDIRECTIONAL":
                return None
            opts.append((key, row[start].offset, row[i-1].end_offset, args))
        arms.append((fields, tuple(opts)))
    op = "DFM DV INTERACT" if owner[2].raw.upper() == "INTERACT" else "DFM DV"
    return owner[0].offset, ("DRCOp", "dv_choice", op, guard[1].value, guard[0].value == "#IFNDEF",
                             guard[0].offset, end[0].end_offset, *arms)


def actual_voltage(n, native, target):
    def get(v, k):
        return v.get(k) if native else getattr(v, k, None)

    def span(v):
        s = v["span"] if native else v
        return get(s, "start_offset"), get(s, "end_offset")

    def leaf(v):
        tag = get(v, "type") if native else type(v).__name__
        return tag, get(v, "name" if tag == "LayerRef" else "value"), *span(v)

    def tag(v):
        return v.get("type") if native and isinstance(v, dict) else type(v).__name__

    def parameters(p):
        return (*span(p), tuple(leaf(get(p,k)) for k in PARAM_FIELDS),
                tuple((get(c,"op"), *span(c), leaf(get(c,"value"))) for c in get(p,"constraints")))

    ms, op = get(n, "modifiers"), get(n, "op")
    if target == "dv_choice":
        cs = [m for m in ms if tag(m) == "IfDef"]
        if len(cs) != 1:
            return None
        c, = cs
        arms = []
        for side in ("then_body", "else_body"):
            rows = get(c,side)
            if not rows or tag(rows[0]) != "VoltageParameters" or any(tag(m) != "VoltageOption" for m in rows[1:]):
                return None
            arms.append((parameters(rows[0]), tuple((get(m,"kind"), *span(m), tuple(map(leaf,get(m,"arguments"))))
                                                    for m in rows[1:])))
        return "DRCOp", target, op, get(c,"name"), get(c,"negated"), *span(c), *arms
    if op == "DFM DV ANALYZE":
        files = [m for m in ms if (isinstance(m, dict) if native else hasattr(m, "kind")) and get(m, "kind") == "RDB"]
        if len(files) == 1 and len(get(files[0], "arguments")) == 1:
            f, = get(files[0], "arguments")
            return "DRCOp", "dv_report", tuple(map(leaf, get(n, "operands"))), get(f, "value"), *span(f)
    elif op in {"DFM DV", "DFM DV INTERACT"}:
        ps = [m for m in ms if (isinstance(m, dict) and m.get("type") == "VoltageParameters" if native
                                else type(m).__name__ == "VoltageParameters")]
        if len(ps) == 1:
            p, = ps
            return "DRCOp", "dv_params", op, *parameters(p)
    return None
