"""Read source ranges and typed selection fields from either public AST format."""


def span(x):
    r = x.get("span", x)
    return r.get("start_offset"), r.get("end_offset")


def shape(v):
    if not isinstance(v, dict):
        return None
    t = v.get("type")
    if t in {"NumberLiteral","LayerRef","StringLiteral"}:
        return t, v.get("name",v.get("value")), *span(v)
    if t == "Constraint":
        key, args = v["op"], (v["value"],)
    elif t == "GeometryOption":
        key, args = v["kind"], v["arguments"]
    elif t == "BinaryOp":
        key, args = v["op"], (v["left"],v["right"])
    else:
        return None
    return t, key, tuple(map(shape,args)), *span(v)


def fields(n, tags):
    op = n.get("expression",n)
    if op.get("type") != "DRCOp" or op["op"] not in tags:
        return None
    return (n["type"], tags[op["op"]], n.get("name"), *span(op),
            *(tuple(map(shape,op[k])) for k in ("operands","constraints","modifiers")), span(n)[1])
