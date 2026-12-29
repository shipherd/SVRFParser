"""Source expectations for complete single-path rows with an unambiguous filename token or spelling."""

_HEADS = {}
for _head in ("DRC AUTOMAP RESULTS DATABASE","LAYER DIRECTORY","LAYOUT TEXT FILE","LVS REPORT",
              "PERC CONSTRAINTS PATH","PERC LDL PROBE PATH","PERC LDL WAIVER PATH","PERC PATTERN PATH",
              "PERC REPORT","PERC SUMMARY REPORT","PERC UPF PATH"):
    _words=tuple(_head.split())
    _HEADS.setdefault(_words[0],[]).append(_words)


def collect(out,row,T):
    if len(row)<3 or row[0].type!=T.IDENT: return
    for head in _HEADS.get(row[0].value,()):
        n=len(head)
        if len(row)<=n or any(t.type!=T.IDENT or t.raw.upper()!=w for t,w in zip(row,head)): continue
        tail=row[n:]
        if len(tail)==1 and tail[0].type==T.STRING:
            name=tail[0].value
        else:
            if any(t.offset!=u.end_offset for t,u in zip(tail[1:],tail)): continue
            if any(t.type not in {T.IDENT,T.NUMBER} and t.raw not in {".","/","$","{","}","-","+","%","~",":","::"} for t in tail): continue
            name="".join(t.raw for t in tail)
            # Avoid a bare keyword from a longer specification such as LVS REPORT UNITS.
            if not any(c in name for c in "./$"): continue
        out[row[0].offset]=("Directive","filename",head,(name,),row[-1].end_offset)
        return


def actual(keys,args,end):
    return "Directive","filename",tuple(keys),tuple(args),end
