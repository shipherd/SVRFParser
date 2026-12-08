"""Compare every marked PATHCHK and DFM ARRAY REGION operation to its source fields."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets
from tests.reference_worked import DECKS, reference_pages


ARRAY = "DFM ARRAY REGION"
_ARRAY = re.compile(r"^\s*\w+\s*=\s*(DFM\s+ARRAY\s+REGION)\s+(\w+)", re.I|re.M)
_FIELD = re.compile(r"\s+(?:(EXACT|HORIZONTAL\s+ONLY|VERTICAL\s+ONLY)|(SIZEX|SIZEY|STEPX|STEPY)\s+(<=|>=|==|!=|<|>)\s+(\d+(?:\.\d+)?))", re.I)
_PATH = re.compile(r"\bPATHCHK\s+",re.I)
_FLAG = re.compile(r"(!\s*)?(POWER|GROUND|LABELED)\b",re.I)
_JOIN = re.compile(r"\s*(&&|\|\|)\s*")
_TOKEN = re.compile(r'"([^"\n]*)"|[\w?]+|[()]')


def atom(kind,m,group,value):
    return kind,m.span(group),value


def array_fields(src):
    for m in _ARRAY.finditer(src):
        layer = atom("LayerRef",m,2,m[2].upper())
        pos = m.end(); fields = []
        while f := _FIELD.match(src,pos):
            if f[1]:
                field = "GeometryOption",f.span(1)," ".join(f[1].upper().split()),()
            else:
                value = atom("NumberLiteral",f,4,float(f[4]))
                bound = "Constraint",(f.start(3),f.end(4)),f[3],value
                field = "GeometryOption",(f.start(2),f.end()),f[2].upper(),(bound,)
            fields.append(field); pos=f.end()
        assert not src[pos:].partition("\n")[0].strip()
        yield ARRAY,(m.start(1),pos),(layer,),tuple(fields)


def path_fields(src):
    def primitive(pos):
        m=_FLAG.match(src,pos); assert m
        field=atom("LayerRef",m,2,m[2].upper())
        return (("UnaryOp",m.span(),"NOT",field) if m[1] else field),m.end()
    for head in _PATH.finditer(src):
        cond,pos=primitive(head.end())
        if join:=_JOIN.match(src,pos):
            right,pos=primitive(join.end())
            cond="BinaryOp",(cond[1][0],pos),join[1],cond,right
        args,fields=[cond],[]
        end=next((i for i in range(pos,len(src)) if src[i] in "}\n"),len(src))
        tokens=list(_TOKEN.finditer(src,pos,end))
        def literal(m):
            return atom("StringLiteral",m,0,m[1] if m[1] is not None else m[0])
        i=0
        while i<len(tokens):
            t=tokens[i]; key=t[0].upper(); i+=1
            if key=="PRINT":
                assert tokens[i][0].upper()=="NETS"
                values=(literal(tokens[i+1]),); i+=2; key="PRINT NETS"
            elif key=="PORTS":
                assert tokens[i][0].upper()=="ALSO"
                i+=1; key="PORTS ALSO"; values=()
            elif key=="LABELNAME":
                values=tuple(map(literal,tokens[i:])); assert values
                i=len(tokens)
            elif key=="BREAKNAME":
                cell,opening,net,closing=tokens[i:i+4]
                assert (opening[0],closing[0])==("(",")")
                values=(("PathBreakCell",(cell.start(),closing.end()),literal(cell),(literal(net),)),)
                i+=4
            else:
                assert len(args)==1 and not fields
                args.append(atom("LayerRef",t,0,key)); continue
            fields.append(("GeometryOption",(t.start(),tokens[i-1].end()),key,values))
        yield "PATHCHK",(head.start(),tokens[-1].end() if tokens else pos),tuple(args),tuple(fields)


def observe(n):
    typ=n["type"]
    if typ in {"LayerRef","StringLiteral","NumberLiteral"}:
        return typ,offsets(n),n.get("name",n.get("value"))
    if typ=="GeometryOption":
        return typ,offsets(n),n["kind"],tuple(map(observe,n["arguments"]))
    if typ=="PathBreakCell":
        return typ,offsets(n),observe(n["cell"]),tuple(map(observe,n["nets"]))
    if typ=="DRCOp":
        assert not n["constraints"]
        return n["op"],offsets(n),tuple(map(observe,n["operands"])),tuple(map(observe,n["modifiers"]))
    children={"Constraint":("value",),"UnaryOp":("operand",),"BinaryOp":("left","right")}[typ]
    return typ,offsets(n),n["op"],*(observe(n[c]) for c in children)


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"),"local reference not configured")
class ReferencePathAndArray(unittest.TestCase):
    def test_complete_source_operations(self):
        pages=dict((t,bs) for t,bs in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])) if t in {ARRAY,"PATHCHK"})
        for title,sizes in ((ARRAY,(2,2,2)),("PATHCHK",(1,1,1,4,1))):
            self.assertEqual(DECKS[title],tuple(range(1,len(pages[title])+1)))
            total=0
            for i,(src,size) in enumerate(zip(pages[title],sizes,strict=True),1):
                with self.subTest(title=title,example=i):
                    expected=list((array_fields if title==ARRAY else path_fields)(src))
                    total+=len(expected)
                    layers={op[2][0][2] for op in expected} if title==ARRAY else {op[2][1][2] for op in expected if len(op[2])==2}
                    for names in re.findall(r"^CONNECT\s+(\w+)\s+(\w+)",src,re.M|re.I):
                        layers.update(n.upper() for n in names)
                    prefix="".join(f"LAYER {n} {k}\n" for k,n in enumerate(sorted(layers),1))
                    if title=="PATHCHK" and layers and not re.search(r"^CONNECT\s",src,re.M|re.I):
                        prefix+="CONNECT "+" ".join(sorted(layers))+"\n"
                    tree=parse(src,strict=True); roots=[tree.to_dict()]; texts=[SvrfPrinter().emit(tree)]
                    self.assertFalse(validate_svrf(prefix+src,strict=True,follow_includes=False).diagnostics)
                    if exe:=os.environ.get("SVRF_NATIVE_EXE"):
                        def run(s,*opts):
                            return subprocess.run([exe,"--strict",*opts,"-"],input=s.encode(),capture_output=True,check=True,timeout=30).stdout
                        roots.append(json.loads(run(src,"--ast","--spans"))); texts.append(run(src,"--format").decode())
                        self.assertEqual(json.loads(run(prefix+src,"--validate","--diagnostics","--no-includes")),[])
                    for root in roots:
                        self.assertEqual(len(root["statements"]),size)
                        self.assertEqual([observe(n) for n in descendants(root) if n.get("op")==title],expected)
                    for formatted in texts:
                        self.assertTrue(tree.structurally_equal(parse(formatted,strict=True)))
            self.assertEqual(total,5)
