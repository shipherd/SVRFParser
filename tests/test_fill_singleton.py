"""Rectangle arrays and singleton property clusters: syntax, source ranges and validation."""
import json
import os
from itertools import product
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


BASE = "LAYER Wire 1\nLAYER Via 2\nVARIABLE Step 3\n"
SINGLE = "DFM PROPERTY SINGLETON"


class FillSingleton(CrossParserChecks):
    def test_fill_fields(self):
        for sep in (" ", "\r\n"):
            bodies = []
            expected = []
            for spacing in (("2",), ("2","Step")):
                for off in ((), ("OFFSET","0"), ("OFFSET","0","9")):
                    for region in ((), ("INSIDE","OF","(-3)","0","5","Step"), ("INSIDE","OF","LAYER","Wire")):
                        pieces = ("RECTANGLES","1.5","(2*Step)",*spacing,*off,*region,"MAINTAIN","SPACING")
                        bodies.append(sep.join(pieces))
                        opts = ([("OFFSET",list(off[1:]))] if off else [])
                        if region:
                            opts.append(("INSIDE OF LAYER",["Wire"]) if region[2]=="LAYER" else ("INSIDE OF",list(region[2:])))
                        expected.append((["1.5","(2*Step)",*spacing], [*opts,("MAINTAIN SPACING",[])]))
            src=BASE+"\n".join(f"F{i}={b}" for i,b in enumerate(bodies))
            tree,_=self.trees(src)
            self.check(src)
            roles=annotate_expression_contexts(tree)
            for stmt,body,(dims,opts) in zip(tree.statements[3:],bodies,expected,strict=True):
                n=stmt.expression
                self.assertEqual((n.op,n.source_text,n.constraints),("RECTANGLES",body,[]))
                self.assertEqual([x.source_text for x in n.operands],dims)
                self.assertEqual([(o.kind,[x.source_text for x in o.arguments]) for o in n.modifiers],opts)
                for x in n.operands:self.assertEqual(roles.semantic_context_for(x),"scalar")
                for o in n.modifiers:
                    for x in o.arguments:
                        self.assertEqual(roles.semantic_context_for(x),"layer" if o.kind=="INSIDE OF LAYER" else "scalar")

    def test_scalar_values_and_layer_kind(self):
        pre=BASE+"E=DFM DIRECTION Wire UP\nAlias=COPY E\nErr=OFFGRID Wire 1\n"
        for rhs,code,site in (
                ("0 2 3","rectangles.dimension","0"),("2 (-1) 3","rectangles.dimension","(-1)"),
                ("2 3 1 (Step-3)","rectangles.dimension","(Step-3)"),
                ("2 3 1 OFFSET (-1)","rectangles.offset","(-1)"),
                ("2 3 1 INSIDE OF 1 0 1 9","rectangles.window","1"),
                ("2 3 1 INSIDE OF 0 8 4 7","rectangles.window","7"),
                ("Missing 2 3","reference.scalar_undefined","Missing"),
                ("2 3 1 INSIDE OF LAYER Missing","reference.undefined","Missing"),
                ("2 3 1 INSIDE OF LAYER Alias","rectangles.layer_kind","Alias"),
                ("2 3 1 INSIDE OF LAYER Err","rectangles.layer_kind","Err")):
            with self.subTest(rhs=rhs):self.check(pre+"F=RECTANGLES "+rhs,"semantic."+code,site)
        self.check(pre+"F=RECTANGLES Step 2 3 OFFSET 7 INSIDE OF LAYER (Wire OR Via)\nG=STAMP F BY Via")

    def test_singleton_fields(self):
        for sep in (" ", "\r\n"):
            win=("INSIDE","OF","(-1)","0","3","4")
            rhs=sep.join(("DFM","PROPERTY","SINGLETON","Wire","Via",*win,*win,"GLOBALXY","DBU",
                          "[MiX=MAX(PROPERTY(Wire,Up))]","!",">","Step","ABSOLUTE","0.1"))
            src=BASE+"P="+rhs+"\nFollowing { COPY Wire }"
            tree,_=self.trees(src);self.check(src)
            n=tree.statements[-2].expression
            self.assertEqual((n.op,n.constraints,n.source_text), (SINGLE,[],rhs))
            self.assertEqual([x.name for x in n.operands],["WIRE","VIA"])
            a,b,g,d,f=n.modifiers
            self.assertEqual([x.kind for x in (a,b,g,d)],["INSIDE OF","INSIDE OF","GLOBALXY","DBU"])
            self.assertEqual((a.source_text,b.source_text),(sep.join(win),sep.join(win)))
            for window in (a,b):self.assertEqual([x.value for x in window.arguments],[-1,0,3,4])
            self.assertEqual((f.name.value,f.negated,f.absolute,f.tolerance.value),("MiX",True,True,0.1))
            self.assertEqual((f.constraints[0].op,f.constraints[0].value.name),(">","STEP"))
            func,=f.expression.args
            self.assertEqual((f.expression.name,func.name,func.args[0].name,func.args[1].value),("MAX","PROPERTY","WIRE","Up"))
        pre=BASE+"E=DFM DIRECTION Wire RIGHT\nErr=OFFGRID Wire 1\n"
        self.check(pre+"P="+SINGLE+" E Err [p=PROPERTY(E,missingLabel)]")
        self.check(pre+"P="+SINGLE+" E Err [p=NIPROPERTY(E,missingLabel,1)]","semantic.property.net_index","E")
        self.check(pre+"P="+SINGLE+" E CORNER")
        self.check(pre+"P="+SINGLE+" Wire Via CORNER","semantic.property.option","CORNER")
        self.check(pre+"P="+SINGLE+" Wire DBU DBU","semantic.property.option","DBU")
        self.check(pre+"P="+SINGLE+" Wire [p=COUNT(Via)]","semantic.property.input","Via")
        self.check(pre+"P="+SINGLE+" Wire [p=PROPERTY_REF(Later)]","semantic.property.reference","Later")
        src=BASE+"P="+SINGLE+" Wire Ghost [p=COUNT(Ghost)+PROPERTY(Ghost,Ghost)]"
        occurrences=[m.span() for m in re.finditer("Ghost",src)]
        self.assertEqual(len(occurrences),4)
        for strict in (False,True):
            severity="error" if strict else "warning"
            want=[("semantic.reference.undefined",severity,*span) for span in occurrences[:3]]
            self.check_diagnostics(src,want,strict)

    def test_boundaries_and_recovery(self):
        for sep in (" ","\r\n"):
            for tail in ("SINGLETON::Mask [p=1]","SINGLETON:Mask [p=1]"):
                n,=self.trees("X=DFM PROPERTY"+sep+tail)[0].statements
                self.assertEqual((n.expression.op,n.expression.operands[0].name),("DFM PROPERTY",tail.split()[0].upper()))
            for tail in ("SINGLETON = COPY Wire","SINGLETON { COPY Wire }"):
                a,b=self.trees("X=DFM PROPERTY"+sep+tail)[0].statements
                self.assertEqual((a.expression.op,b.source_text),("DFM PROPERTY",tail))
            for head,tail in (("RECTANGLES 1 2 3","OFFSET = COPY Wire"),("RECTANGLES 1 2 3 OFFSET 2","MAINTAIN { COPY Wire }"),
                              (SINGLE+" Wire", "CORNER = COPY Via"),(SINGLE+" Wire [p=1]","DBU { COPY Wire }")):
                a,b=self.trees("X="+head+sep+tail)[0].statements
                self.assertEqual((a.expression.source_text,b.source_text),(head,tail))
        for op in ("RECTANGLES","RECTANGLES 2 3","RECTANGLES 2 3 1 OFFSET","RECTANGLES 2 3 1 MAINTAIN",
                   "RECTANGLES 2 3 1 INSIDE OF LAYER","RECTANGLES 2 3 1 INSIDE OF 1 2 3",
                   "RECTANGLES 2 3 1 INSIDE OF -1 0 2 3","RECTANGLES 2 3 1 OFFSET 2 OFFSET 3",
                   "RECTANGLES 2 3 1 INSIDE OF LAYER Wire INSIDE OF 0 0 3 4",
                   SINGLE,SINGLE+" Wire OVERLAP",SINGLE+" Wire INSIDE OF 0 0 3",SINGLE+" Wire [q=1] CORNER"):
            src="F="+op+"\nKeep { COPY Wire }"
            with self.subTest(op=op):
                tree,ds=parse_with_diagnostics(src)
                self.assertTrue(ds);bad,tail=tree.statements
                self.assertIsInstance(bad,ast.ErrorNode)
                self.assertEqual((tail.name,tail.start_offset),("KEEP",src.index("Keep")))
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(json.loads(self.native(src,"--ast")),json.loads(json.dumps(tree.to_dict(False))))

    def test_virtual_secondary(self):
        for deriv in (SINGLE+" Wire [p=1]","DFM PROPERTY NET Wire [p=1]"):
            pre=BASE+"Virtual="+deriv+"\nAlias=Virtual\n"
            for body,site in (("DFM PROPERTY Wire Alias OVERLAP [q=AREA(Alias)]","Alias"),
                              ("DFM PROPERTY MERGE Wire Alias [q=PERIM(Alias)]","Alias"),
                              (SINGLE+" Alias [q=AREA(Alias)]","Alias"),
                              ("DFM PROPERTY NET Wire Alias [q=AREA(Alias)]","Alias"),
                              ("DFM PROPERTY SELECT SECONDARY Wire Alias [q=AREA(Alias)] SELECT Alias",""),
                              ("DFM PROPERTY SELECT SECONDARY Wire Alias SELECT Alias [q=AREA(Alias)]","Alias")):
                with self.subTest(deriv=deriv,body=body):
                    src=pre+"X="+body
                    if site:self.check(src,"semantic.property.virtual_geometry",site)
                    else:
                        pos=src.index("AREA(Alias)")+5
                        self.check_diagnostics(src,[("semantic.property.virtual_geometry","error",pos,pos+5)])
            self.check(pre+"P="+SINGLE+" Alias [x=COUNT(Alias)+PROPERTY(Alias,MiX)]")
        pre=BASE+"#IFDEF Mode\nV="+SINGLE+" Wire\n#ELSE\nV=COPY Wire\n#ENDIF\n"
        body="P="+SINGLE+" V [x=AREA(V)]"
        self.check(pre+body)
        self.check(pre+"#IFDEF Mode\n"+body+"\n#ENDIF","semantic.property.virtual_geometry","V")
        self.check(pre+"#IFNDEF Mode\n"+body+"\n#ENDIF")
        self.check(BASE+"V="+SINGLE+" Wire\nDMACRO Sub V { "+body+" }")

    def test_ordinal_contexts(self):
        pre=BASE+"S="+SINGLE+" Wire Via [p="
        for expr in ("NETPROPERTY(Wire,Tag)","NETID(Via)","GLOBALNETID(Wire)","PSNETID(Wire)",
                     "SPROPERTY(Wire,Tag)","PSPROPERTY(Via,Tag)"):
            self.check(pre+expr+"]","semantic.property.ordinal",expr)
        for expr in ("NETPROPERTY(Wire,tag,1)","PROPERTY(Wire,tag)","NETVPROPERTY(Wire,tag)",
                     "SVPROPERTY(Via,tag)","VPROPERTY(Wire,tag)","VNETID(NETID(Wire))","VNETID(GLOBALNETID(Via))",
                     "VSTRING(PSNETID(Wire))","VSTRING(SPROPERTY(Wire,Tag))","VSTRING(PSPROPERTY(Via,Tag))"):
            self.check(pre+expr+"]")
        for op in ("DFM PROPERTY",SINGLE):
            self.check(BASE+"P="+op+" Wire INSIDE OF 0 0 3 4 [p=VSTRING(PSNETID(Wire,1))]",
                       "semantic.property.window_function","PSNETID(Wire,1)")

    def test_guarded_contracts_together(self):
        branches=((False,-1),(False,0),(False,2),(True,2))
        parts=[BASE];pos=len(BASE);want=[]
        for i,(yes,no) in enumerate(product(branches,repeat=2)):
            step,layer=f"Gap{i}",f"Src{i}"
            def declarations(state):
                virtual,n=state
                op=SINGLE+" Wire" if virtual else "RECTANGLES 1 2 3"
                return f"VARIABLE {step} {n}\n{layer}={op}\n"
            prefix="#IFDEF Mode\n"+declarations(yes)+"#ELSE\n"+declarations(no)+"#ENDIF\n"
            parts.append(prefix);pos+=len(prefix)
            for j,(guard,v,n) in enumerate((("#IFDEF Mode\n",*yes),("#IFNDEF Mode\n",*no),
                    ("",yes[0] if yes[0]==no[0] else None,yes[1] if yes[1]==no[1] else None))):
                fill=f"F{i}_{j}=RECTANGLES 1 2 {step} OFFSET {step}\n"
                prop=f"S{i}_{j}={SINGLE} {layer} [p=AREA({layer})]\n"
                where=pos+len(guard)
                for code,at,length,known_bad in (
                        ("rectangles.dimension",fill.index(step),len(step),n is not None and n<=0),
                        ("rectangles.offset",fill.rindex(step),len(step),n is not None and n<0),
                        ("property.virtual_geometry",len(fill)+prop.rindex(layer),len(layer),v is True)):
                    if known_bad:want.append(("semantic."+code,"error",where+at,where+at+length))
                block=guard+fill+prop+("#ENDIF\n" if guard else "")
                parts.append(block);pos+=len(block)
        src="".join(parts)
        self.trees(src)
        for strict in (False,True):self.check_diagnostics(src,want,strict)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"local reference not configured")
class ReferenceFillSingleton(CrossParserChecks):
    def test_worked_fields(self):
        counts={}
        for topic,blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if topic not in {"RECTANGLES",SINGLE}: continue
            counts[topic]=len(blocks)
            for i,src in enumerate(blocks,1):
                deps=("LAYER Layer1 1\nVARIABLE Threshold 1\nVARIABLE Distance 1\n" if topic==SINGLE else
                      {3:"LAYER Poly 1\n",5:"LAYER Active 1\nLAYER Poly 2\nLAYER Nwell 3\n"}.get(i,""))
                self.check(deps+src)
                for root in self.trees(src)[1]:
                    n,=(v for v in descendants(root) if v.get("op")==topic)
                    if topic=="RECTANGLES":
                        m=re.search(r"(?im)=\s*(RECTANGLES\b[^/\r\n]*)",src)
                        words=list(re.finditer(r"\S+",m[1]))
                        def site(w):return m.start(1)+w.start(),m.start(1)+w.end()
                        self.assertEqual(offsets(n),(site(words[0])[0],site(words[-1])[1]))
                        j=1
                        for val in n["operands"]:
                            self.assertEqual((val["type"],val["value"],offsets(val)),("NumberLiteral",int(words[j][0]),site(words[j])))
                            j+=1
                        self.assertIn(j,(4,5))
                        for f in n["modifiers"]:
                            start=j
                            for k in f["kind"].split():self.assertEqual(words[j][0].upper(),k);j+=1
                            for x in f["arguments"]:
                                w=words[j];j+=1
                                self.assertEqual((x.get("name",x.get("value")),offsets(x)),(int(w[0]) if w[0].isdigit() else w[0].upper(),site(w)))
                            self.assertEqual(offsets(f),(site(words[start])[0],site(words[j-1])[1]))
                        self.assertEqual(j,len(words))
                    else:
                        m=re.search(r"(?is)\b(DFM\s+PROPERTY\s+SINGLETON\s+(\w+)\s*\[\s*(-)\s*=\s*(MAX\s*\(\s*PROPERTY\s*\((\w+),\s*(\w+)\)\))\s*]\s*>\s*(\w+))",src)
                        self.assertEqual(offsets(n),m.span(1))
                        inp,=n["operands"];f,=n["modifiers"];call,=f["expression"]["args"];bound,=f["constraints"]
                        self.assertEqual((inp["name"],offsets(inp),f["name"]["value"],offsets(f["name"])),(m[2].upper(),m.span(2),m[3],m.span(3)))
                        self.assertEqual((f["expression"]["name"],offsets(f["expression"]),call["name"]),("MAX",m.span(4),"PROPERTY"))
                        self.assertEqual([(x.get("name",x.get("value")),offsets(x)) for x in call["args"]],[(m[5].upper(),m.span(5)),(m[6],m.span(6))])
                        self.assertEqual((bound["op"],bound["value"]["name"],offsets(bound["value"])),(">",m[7].upper(),m.span(7)))
        self.assertEqual(counts,{"RECTANGLES":5,SINGLE:1})
