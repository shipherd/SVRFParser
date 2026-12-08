"""Check worked transitions against token spans read independently from each deck."""
import json
import os
import re
import subprocess
import unittest
from decimal import Decimal
from pathlib import Path

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


def signature(node):
    t=node["type"]
    key = (node["kind"] if t=="TransitionClause" else node["op"] if t=="Constraint" else
           node["name"] if t=="LayerRef" else Decimal(str(node["value"])) if t=="NumberLiteral" else node["value"])
    children = node["arguments"] if t=="TransitionClause" else [node["value"]] if t=="Constraint" else []
    return t,key,offsets(node),tuple(map(signature,children))


class WorkedFields:
    def __init__(self, source, start, end):
        self.words=[]
        self.joined=[]
        self.index=0
        for m in re.compile(r'//[^\r\n]*|\S+').finditer(source,start,end):
            if m[0].startswith("//"):
                continue
            # One printed quartet joins two equal decimals. Do not edit the source.
            if pair:=re.fullmatch(r'(\d*\.\d+)\1',m[0]):
                mid=m.start()+len(pair[1])
                self.words.extend(((pair[1],m.start(),mid),(pair[1],mid,m.end())))
                self.joined.append(mid)
            else:
                self.words.append((m[0],m.start(),m.end()))

    def peek(self):
        return self.words[self.index][0].upper() if self.index<len(self.words) else ""

    def word(self):
        v=self.words[self.index]
        self.index+=1
        return v

    def number(self):
        return bool(re.fullmatch(r'(\d+(\.\d*)?|\.\d+)',self.peek()))

    def leaf(self,t):
        s,a,b=self.word()
        key = Decimal(s) if t=="NumberLiteral" else s.upper() if t=="LayerRef" else s
        return t,key,(a,b),()

    def make(self,t,key,start,children):
        return t,key,(start,self.words[self.index-1][2]),tuple(children)

    def field(self):
        k,a,_=self.word()
        k=k.upper()
        children=[]
        if k=="USEVIAS":
            while self.peek()!="SPACE1":
                children.append(self.leaf("StringLiteral"))
        elif k in {"SPACE1","SPACE2","SPACE3"}:
            children.append(self.leaf("NumberLiteral"))
            if self.peek() in {"METALSPACE","VIASPACE"}:
                children.append(self.field())
        elif k in {"VIAENC1","VIAENC2"}:
            children.append(self.leaf("LayerRef"))
            while self.peek()=="GOOD":
                children.append(self.field())
        elif k in {"METALSPACE","VIASPACE"}:
            width=3 if k=="METALSPACE" else 2
            while self.number():
                begin=self.words[self.index][1]
                row=[self.leaf("NumberLiteral") for _ in range(width)]
                children.append(self.make("TransitionClause",None,begin,row))
        elif k=="START":
            op,b,_=self.word()
            bound=self.leaf("NumberLiteral")
            children.append(self.make("Constraint",op,b,[bound]))
        elif k in {"MINEDGE1","MINEDGE2","SIZE3","ENC1","ENC2","GOOD"}:
            while self.number():
                children.append(self.leaf("NumberLiteral"))
            assert len(children) in ((4,) if k=="GOOD" else (1,2) if k.startswith("ENC") else (1,))
        elif k not in {"COVERVIAS","OUTPUT1","OUTPUT2","OUTPUT3"}:
            raise AssertionError("Unexpected field in worked transition: "+k)
        return self.make("TransitionClause",k,a,children)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"local reference not configured")
class ReferenceTransition(unittest.TestCase):
    def check(self,src,tree,expected):
        assignments=list(re.finditer(r'(?im)^\s*([\w.]+)\s*=\s*',src))
        nodes=[n for n in tree["statements"] if n["type"]=="LayerAssignment"]
        self.assertEqual([n["name"] for n in nodes],[m[1].upper() for m in assignments])
        layers=set()
        count=0
        quartets=[]
        joins=[]
        for i,(m,n) in enumerate(zip(assignments,nodes,strict=True)):
            end=assignments[i+1].start() if i+1<len(nodes) else len(src)
            w=WorkedFields(src,m.end(),end)
            op=n["expression"]
            if w.peek()!="DFM":
                left=w.leaf("LayerRef"); operator=w.word()[0].upper(); right=w.leaf("LayerRef")
                self.assertEqual((op["op"],signature(op["left"]),signature(op["right"])),(operator,left,right))
                self.assertFalse(w.peek())
                continue
            _,start,_=w.word()
            self.assertEqual(w.word()[0].upper(),"TRANSITION")
            count+=1
            operands=[w.leaf("LayerRef") for _ in range(3)]
            fields=[]
            while w.peek():
                fields.append(w.field())
            self.assertEqual((op["type"],op["op"],op["constraints"]),("DRCOp","DFM TRANSITION",[]))
            self.assertEqual(list(map(signature,op["operands"])),operands)
            self.assertEqual(list(map(signature,op["modifiers"])),fields)
            self.assertEqual(offsets(op),(start,w.words[-1][2]))
            layers.update(x[1] for x in operands)
            for _,key,_,children in fields:
                if key in {"VIAENC1","VIAENC2"}:
                    layers.add(children[0][1])
                if key=="VIAENC1":
                    quartets.append(children[1][3])
            joins.extend(w.joined)
        if quartets:
            self.assertEqual(len(joins),1)
            self.assertEqual([quartets[0][0][2][1],quartets[0][1][2][0]],[joins[0]]*2)
            self.assertEqual([[x[1] for x in q] for q in quartets],[[x[1] for x in quartets[1]]]*3)
            for q in quartets[1:]:
                self.assertLess(q[0][2][1],q[1][2][0])
        self.assertEqual(count,expected)
        return layers-{m[1].upper() for m in assignments}

    def test_worked_transitions(self):
        pages=dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])))
        for index,(src,count) in enumerate(zip(pages["DFM TRANSITION"],(3,3,6,3),strict=True),1):
            with self.subTest(index=index):
                tree=parse(src,strict=True)
                layers=self.check(src,tree.to_dict(),count)
                scoped="".join(f"LAYER {k} {i}\n" for i,k in enumerate(sorted(layers),1))+src
                self.assertFalse(validate_svrf(scoped,strict=True,follow_includes=False).diagnostics)
                outputs=[SvrfPrinter().emit(tree)]
                if exe:=os.getenv("SVRF_NATIVE_EXE"):
                    def run(text,*opts):
                        return subprocess.run([exe,"--strict",*opts,"-"],input=text.encode(),capture_output=True,
                                              timeout=20,check=True).stdout
                    self.assertEqual(self.check(src,json.loads(run(src,"--ast","--spans")),count),layers)
                    self.assertEqual(json.loads(run(scoped,"--validate","--no-includes","--diagnostics")),[])
                    outputs.append(run(src,"--format").decode())
                for formatted in outputs:
                    self.assertTrue(tree.structurally_equal(parse(formatted,strict=True)))
