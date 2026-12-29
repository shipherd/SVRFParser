"""Source-derived fields of complete, single-line stamp and edge direction assignments."""
import re
from geometry_anchor_tree import actual

TAGS={"stamp_by","stamp_abut","dfm_direction"}
PROTECTED=re.compile(r"^[ \t]*[\w.]+[ \t]*=[ \t]*(?:STAMP\b|DFM[ \t]+DIRECTION\b)",re.I|re.M|re.ASCII)
MANHATTAN={"LEFT","RIGHT","UP","DOWN","VERTICAL","HORIZONTAL","ORTHOGONAL"}
FACING=MANHATTAN|{"A45","A135","A225","A315","POS45","NEG45"}


def collect(out,row,tokens,end,T):
    if (len(row)<6 or row[1].raw!="=" or row[0].type!=T.IDENT or row[2].type!=T.IDENT
            or row[2].value not in {"STAMP","DFM"}):
        return
    j=end
    while j<len(tokens) and tokens[j].type==T.NEWLINE:
        j+=1
    if j<len(tokens) and not (tokens[j].type in {T.EOF,T.PREPROCESSOR,T.RULE_COMMENT} or tokens[j].raw=="}"
                              or j+1<len(tokens) and tokens[j+1].raw in {"=","{"}):
        return  # A following plain row may contain another field of this assignment.
    def word(t,s):return t.type==T.IDENT and t.value==s
    def leaf(t):
        kind={T.IDENT:"LayerRef",T.STRING:"StringLiteral",T.NUMBER:"NumberLiteral"}.get(t.type)
        if kind: return kind,t.value,t.offset,t.end_offset
    a,b=row[2].offset,row[-1].end_offset
    if row[2].value=="STAMP":
        if len(row) not in {6,8} or not word(row[4],"BY"):
            return
        l,r=leaf(row[3]),leaf(row[5])
        if not l or not r:return
        if any(t.type==T.IDENT and t.value in {"BY","ABUT","ALSO","AND","OR","NOT","XOR"} for t in (row[3],row[5])):return
        expr=("STAMP",a,row[5].end_offset,l,r)
        tag="stamp_by"
        if len(row)==8:
            if not (word(row[6],"ABUT") and word(row[7],"ALSO")):return
            tag="stamp_abut"
            expr=("ConstrainedExpr",a,b,expr,(("ABUT ALSO",row[6].offset,b,()),))
    else:
        if not word(row[3],"DIRECTION") or row[5].type!=T.IDENT or row[5].value not in FACING:return
        layer=leaf(row[4])
        if not layer or row[4].type==T.IDENT and row[4].value in FACING|{"EXTEND","INPLACE","BY"}:return
        mode=row[5];fields=[(mode.value,mode.offset,mode.end_offset,())]
        i=6
        if i<len(row) and word(row[i],"EXTEND"):
            if i+2>=len(row) or mode.value not in MANHATTAN or not word(row[i+1],"BY"):return
            t=row[i+2];val=leaf(t)
            if not val:return
            if t.type==T.STRING:val=("DfmPropertyLabel",*val[1:])
            fields.append(("EXTEND BY",row[i].offset,t.end_offset,(val,)))
            i+=3
        if i<len(row) and word(row[i],"INPLACE"):
            fields.append(("INPLACE",row[i].offset,row[i].end_offset,()))
            i+=1
        if i!=len(row):return
        tag="dfm_direction";expr=("DFM DIRECTION",a,b,(layer,),tuple(fields))
    out[row[0].offset]="LayerAssignment",tag,(row[0].value,row[0].offset,b,expr)
