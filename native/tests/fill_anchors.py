"""Read complete rectangle-fill assignments from source tokens, independently of the parser."""
import re

TAG = "rectangles_fill"
PROTECTED = re.compile(r"^[ \t]*[\w.]+[ \t]*=[ \t]*(RECTANGLES\b|DFM[ \t]+PROPERTY[ \t]+(?:SINGLETON|NET)\b)", re.I|re.M|re.ASCII)


def collect(out, row, tokens, end, T):
    if len(row)<6 or row[0].type!=T.IDENT or row[1].raw!="=" or row[2].value!="RECTANGLES":
        return
    j=end
    while j<len(tokens) and tokens[j].type==T.NEWLINE:
        j+=1
    if j<len(tokens) and not (tokens[j].type in {T.EOF,T.PREPROCESSOR,T.RULE_COMMENT} or tokens[j].raw=="}"
                              or j+1<len(tokens) and tokens[j+1].raw in {"=","{"}):
        return  # Do not grade a possibly wrapped assignment as a complete row.
    i=3
    def scalar():
        nonlocal i
        if i>=len(row) or row[i].type not in {T.NUMBER,T.IDENT} or row[i].value in {"OFFSET","INSIDE","MAINTAIN"}:
            return None
        a=row[i];i+=1
        left=("NumberLiteral" if a.type==T.NUMBER else "LayerRef",a.value,a.offset,a.end_offset)
        if i+1<len(row) and row[i].raw=="-" and row[i+1].type==T.IDENT:
            b=row[i+1];i+=2
            return "-",a.offset,b.end_offset,left,("LayerRef",b.value,b.offset,b.end_offset)
        return left
    values=[]
    while len(values)<4 and (x:=scalar()) is not None:
        values.append(x)
    if len(values)<3:return
    fields=[]
    while i<len(row):
        start=i;key=row[i].value;i+=1
        args=[]
        if key=="OFFSET":
            while len(args)<2 and (x:=scalar()) is not None:args.append(x)
            if not args:return
        elif key=="INSIDE" and i<len(row) and row[i].value=="OF":
            i+=1
            if i<len(row) and row[i].value=="LAYER":
                i+=1
                if i>=len(row) or row[i].type not in {T.IDENT,T.NUMBER,T.STRING}:return
                t=row[i];i+=1;key="INSIDE OF LAYER"
                args=[({T.IDENT:"LayerRef",T.NUMBER:"NumberLiteral",T.STRING:"StringLiteral"}[t.type],t.value,t.offset,t.end_offset)]
            else:
                key="INSIDE OF"
                args=[scalar() for _ in range(4)]
                if None in args:return
        elif key=="MAINTAIN" and i<len(row) and row[i].value=="SPACING":
            i+=1;key="MAINTAIN SPACING"
        else:return
        fields.append((key,row[start].offset,row[i-1].end_offset,tuple(args)))
    a,b=row[0].offset,row[-1].end_offset
    out[a]="LayerAssignment",TAG,(row[0].value,a,b,("RECTANGLES",row[2].offset,b,tuple(values),tuple(fields)))
