"""Project only the located fields checked by independent geometry row readers."""

def actual(v, tag):
    def project(n):
        if not isinstance(n,dict):
            return None
        kind=n.get("type")
        sp=n.get("span",n)
        a,b=sp["start_offset"],sp["end_offset"]
        if kind=="LayerAssignment":
            return n["name"],a,b,project(n["expression"])
        if kind=="BinaryOp":
            return n["op"],a,b,project(n["left"]),project(n["right"])
        if kind in {"DRCOp","ConstrainedExpr"}:
            if n["constraints"] or any(not isinstance(f,dict) or f.get("type")!="GeometryOption" for f in n["modifiers"]):
                return None
            fs=tuple(map(project,n["modifiers"]))
            if kind=="ConstrainedExpr":
                return kind,a,b,project(n["expr"]),fs
            return n["op"],a,b,tuple(map(project,n["operands"])),fs
        if kind=="GeometryOption":
            return n["kind"],a,b,tuple(map(project,n["arguments"]))
        return kind,n.get("name",n.get("value")),a,b
    return v["type"],tag,project(v)
