"""Independent source fields for bounded prefix/postfix edge and path lengths."""
import re

PATH_OPS = {"PATH LENGTH":"path_length", "NOT PATH LENGTH":"not_path_length"}
EDGE_OPS = {"LENGTH":"edge_length", "NOT LENGTH":"not_edge_length"}
OPS = PATH_OPS | EDGE_OPS
PROTECTED = re.compile(r"\bLENGTH\b", re.I | re.ASCII)
_CMP = {"<","<=",">",">=","==","!="}


def collect(out, row, tokens, end, T):
    def word(i, value):
        return 0<=i<len(row) and row[i].type==T.IDENT and row[i].value==value
    def symbol(i, value):
        return 0<=i<len(row) and row[i].raw==value
    def atom(i):
        if not 0<=i<len(row) or row[i].type not in {T.IDENT,T.STRING,T.NUMBER}:
            return None,i
        t=row[i]
        j=i+1
        while j+1<len(row) and row[j].raw in {":","::"} and row[j+1].type in {T.IDENT,T.NUMBER}:
            j+=2
        if t.type==T.IDENT or j>i+1:
            kind,value="LayerRef","".join(x.raw for x in row[i:j]).upper()
        else:
            kind,value=("StringLiteral" if t.type==T.STRING else "NumberLiteral"),t.value
        return (kind,value,t.offset,row[j-1].end_offset),j
    def operand(i):
        if not symbol(i,"("):
            return atom(i)
        a,j=atom(i+1)
        if a is None: return None,i
        if symbol(j,")"):
            return (*a[:2],row[i].offset,row[j].end_offset),j+1
        if not (word(j,"OR") and word(j+1,"EDGE")): return None,i
        b,j=atom(j+2)
        if b is None or not symbol(j,")"): return None,i
        return ("BinaryOp","OR EDGE",(a,b),row[i].offset,row[j].end_offset),j+1
    def bounds(i):
        cs=[]
        while i<len(row) and row[i].raw in _CMP:
            t=row[i];v,i=atom(i+1)
            if v is None or v[0]=="StringLiteral" or len(cs)==2: return (),i
            cs.append(("Constraint",t.raw,(v,),t.offset,v[-1]))
        return tuple(cs),i
    for i,t in enumerate(row):
        if t.type!=T.IDENT or t.value!="LENGTH" or symbol(i-1,":") or symbol(i-1,"::"): continue
        path=word(i-1,"PATH") and not (symbol(i-2,":") or symbol(i-2,"::"))
        h=i-1 if path else i
        neg=word(h-1,"NOT")
        op=("NOT " if neg else "")+("PATH LENGTH" if path else "LENGTH")
        first=h-neg; i+=1
        if i<len(row) and row[i].raw in _CMP:
            # Only claim a simple postfix source whose left boundary is visible.
            first-=1
            while first>=2 and row[first-1].raw in {":","::"}: first-=2
            layer,stop=atom(first)
            if stop!=h-neg: continue
        else:
            layer,i=operand(i)
        if layer is None: continue
        cs,i=bounds(i)
        if not cs: continue
        ms=()
        if path and word(i,"ANGULAR") and word(i+1,"TOLERANCE"):
            j=i;angles,i=bounds(i+2)
            if not angles: continue
            ms=(("GeometryOption","ANGULAR TOLERANCE",angles,row[j].offset,row[i-1].end_offset),)
        if symbol(first-1,"(") and symbol(i,")"):
            first-=1;i+=1
            if first and not (symbol(first-1,"=") or word(first-1,"EDGE")): continue
        elif first and row[first-1].raw not in {"=","{"}: continue
        if i<len(row) and not symbol(i,"}"): continue
        if i==len(row):
            j=end
            while tokens[j].type==T.NEWLINE: j+=1
            if not (tokens[j].type in {T.EOF,T.PREPROCESSOR,T.RULE_COMMENT} or tokens[j].raw=="}" or
                    j+1<len(tokens) and tokens[j+1].raw in {"=","{"}): continue
        a,b=row[first].offset,row[i-1].end_offset
        out[a]=("DRCOp",OPS[op],None,a,b,(layer,),cs,ms,b)
