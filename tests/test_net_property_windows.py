"""NET property ownership and original-layer windows, checked against independent expectations."""
import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


NET = "DFM PROPERTY NET"
WINDOWS = ("LAYOUT WINDOW LAYER", "LAYOUT WINDEL LAYER")
BASE = "LAYER Wire 1\nLAYER Via 2\nLAYER Both 1 2\n"


def formula(n):
    if isinstance(n,ast.FuncCall):
        return (n.name,*(formula(x) for x in n.args))
    if isinstance(n,ast.BinaryOp):
        return (n.op,formula(n.left),formula(n.right))
    if isinstance(n,ast.LayerRef):
        return n.name
    if isinstance(n,ast.StringLiteral):
        return ("label",n.value)
    if isinstance(n,ast.NumberLiteral):
        return n.value
    raise AssertionError(type(n).__name__)


class NetPropertyWindows(CrossParserChecks):
    def test_net_fields_and_roles(self):
        for sep in (" ", "\r\n"):
            field="[MiX=MAX(PROPERTY(Wire,TaG))]"+sep+"! >= 1 < Scale ABSOLUTE .01"
            rhs=sep.join(("DFM","PROPERTY","NET","Wire","Via",field,"[-=PROPERTY_REF(MiX)]"))
            src=BASE+"VARIABLE Scale 8\nN="+rhs+"\nZ=DFM PROPERTY NET Both"
            t,_=self.trees(src);self.check(src)
            n,z=(stmt.expression for stmt in t.statements[-2:])
            self.assertEqual((n.op,n.source_text,n.constraints),(NET,rhs,[]))
            self.assertEqual([x.source_text for x in n.operands],["Wire","Via"])
            self.assertEqual((z.op,[x.name for x in z.operands],z.modifiers),(NET,["BOTH"],[]))
            f,g=n.modifiers
            self.assertIsInstance(f,ast.DfmPropertyDefinition)
            self.assertEqual((f.name.value,f.source_text,f.negated,f.absolute,f.tolerance.value),("MiX",field,True,True,.01))
            self.assertEqual([(x.op,x.value.source_text) for x in f.constraints],[(">=","1"),("<","Scale")])
            self.assertEqual(formula(f.expression),("MAX",("PROPERTY","WIRE",("label","TaG"))))
            self.assertEqual((g.negated,g.absolute,g.constraints,g.tolerance),(False,False,[],None))
            self.assertEqual(formula(g.expression),("PROPERTY_REF",("label","MiX")))
            roles=annotate_expression_contexts(t)
            for x in (*n.operands,f.expression.args[0].args[0]):
                self.assertEqual(roles.semantic_context_for(x),"layer")
            for x in (f.tolerance,*(c.value for c in f.constraints)):
                self.assertEqual(roles.semantic_context_for(x),"scalar")
            self.assertEqual(roles.semantic_context_for(f.expression.args[0].args[1]),"literal")

    def test_net_references_and_bounds(self):
        for tail,err,site in (
                ("[p=COUNT(Both)]","property.input","Both"),
                ("[p=PROPERTY_REF(Later)] [Later=1]","property.reference","Later"),
                ("[p=PROPERTY(Wire)]","property.arity","PROPERTY(Wire)"),
                ("[p=1] > 4 < 2","property.interval","< 2"),
                ("[p=1] == 1 ABSOLUTE (-1)","select.tolerance","(-1)")):
            src=BASE+"N="+NET+" Wire Via "+tail
            pos=src.index(site,src.index("[p="))
            self.check_diagnostics(src,[("semantic."+err,"error",pos,pos+len(site))])
        self.check(BASE+"N="+NET+" Wire [p=1] > 0 ABSOLUTE\nR="+NET+" N [q=COUNT(N)+PROPERTY(N,p)]")
        # A partial deck need not contain the CONNECT statement supplying node IDs.
        self.check(BASE+"E=DFM DIRECTION Wire UP\nN="+NET+" E Via [p=COUNT(E)]")

    def test_virtual_and_indexed_sources(self):
        geom="P=DFM PROPERTY Src [q=AREA(Src)]"
        secondary="P=DFM PROPERTY Wire Src OVERLAP [q=AREA(Src)]"
        ni="P=DFM PROPERTY Wire Src OVERLAP [q=NIPROPERTY(Src,CaseTag,1)]"
        producers={"net":NET+" Wire","one":"DFM PROPERTY SINGLETON Wire","physical":"RECTANGLES 1 2 3"}
        for left,a in producers.items():
            for right,b in producers.items():
                prefix=BASE+"#IFDEF Mode\nV="+a+"\n#ELSE\nV="+b+"\n#ENDIF\nSrc=V\n"
                for expr,code,reject in ((geom,"virtual_geometry",left==right=="net"),
                        (secondary,"virtual_geometry","physical" not in (left,right)),
                        (ni,"net_index","net" not in (left,right))):
                    with self.subTest(left=left,right=right,expr=expr):
                        self.check(prefix+expr,"semantic.property."+code if reject else None,"Src")
        self.check(BASE+"Src="+NET+" Wire\nP="+NET+" Src [q=NIPROPERTY(Src,CaSe,1)]")
        self.check(BASE+"Src="+NET+" Wire\nDMACRO Sub Src { "+geom+" }")
        self.check(BASE+"Src=Wire\n"+ni,"semantic.property.net_index","Src")
        self.check(BASE+ni+"\nSrc="+NET+" Wire")  # Forward provenance is not proof of an error.

    def test_window_operand_identity_and_roles(self):
        for head in WINDOWS:
            for sep in (" ","\r\n"):
                rhs=sep.join((*head.split(),"Both",'"Wire"',"17","Via","NET::Mask"))
                src=BASE+rhs+"\nLAYOUT WINDOW CLIP YES\nFollowing { COPY Wire }"
                t,_=self.trees(src);self.check(src)
                w,clip,rule=t.statements[-3:]
                self.assertEqual((w.keywords,w.source_text,clip.keywords,rule.name),
                                 (head.split(),rhs,["LAYOUT","WINDOW","CLIP"],"FOLLOWING"))
                self.assertEqual([(type(x).__name__,x.source_text) for x in w.arguments],[
                    ("LayerRef","Both"),("StringLiteral",'"Wire"'),("NumberLiteral","17"),
                    ("LayerRef","Via"),("LayerRef","NET::Mask")])
                roles=annotate_expression_contexts(t)
                for x in w.arguments:self.assertEqual(roles.semantic_context_for(x),"layer")
            self.check(BASE+head+' 0 1048575 Both')
            self.check(BASE+head+' "17"',"semantic.reference.undefined",'"17"')
            for x in ("-1","1.5","1048576"):
                self.check(BASE+head+" "+x,"semantic.window_layer.layer_number",x)
            for x in ("Derived","(Wire OR Via)"):
                self.check(BASE+"Derived=COPY Wire\n"+head+" "+x,"semantic.window_layer.original_layer",x)
            self.check(BASE+head+" Future\nLAYER Future 10")
            pre=BASE+"#IFDEF Mode\nSrc=COPY Wire\n#ELSE\nLAYER Src 9\n#ENDIF\n"
            self.check(pre+head+" Src","semantic.window_layer.original_layer","Src",strict=False,severity="warning")
            self.check(pre+head+" Src","semantic.window_layer.original_layer","Src")
            self.check(pre+"#IFDEF Mode\n"+head+" Src\n#ENDIF","semantic.window_layer.original_layer","Src")
            self.check(pre+"#IFNDEF Mode\n"+head+" Src\n#ENDIF")

    def test_conditional_formula_values(self):
        pre=BASE+"#IFDEF Mode\nSrc="+NET+" Wire\n#ELSE\nSrc=RECTANGLES 1 2 3\n#ENDIF\n"
        for nl in ("\n","\r\n"):
            expr=("COUNT(Wire) ?\n#IFDEF Mode\nMAX(PROPERTY(Src,MiX))\n#ELSE\n"
                  "#IFNDEF Mode\nAREA(Src)\n#ELSE\nCOUNT(NotAnInput)\n#ENDIF\n#ENDIF\n: 4")
            src=(pre+"P="+NET+" Wire Src [Case="+expr+"] > 0").replace("\n",nl)
            t,_=self.trees(src); self.check(src)
            f=t.statements[-1].expression.modifiers[0]
            outer=f.expression.right.left;inner=outer.else_body[0]
            self.assertEqual((outer.directive,inner.directive,outer.name,inner.name),("#IFDEF","#IFNDEF","MODE","MODE"))
            self.assertEqual((outer.source_text[:6],outer.source_text[-6:]),("#IFDEF","#ENDIF"))
            self.assertEqual((formula(outer.then_body[0]),formula(inner.then_body[0]),formula(inner.else_body[0])),
                             (("MAX",("PROPERTY","SRC",("label","MiX"))),("AREA","SRC"),("COUNT","NOTANINPUT")))
            self.assertEqual((f.expression.right.right.value,f.constraints[0].value.value),(4,0))
            bad=src.replace("MAX(PROPERTY(Src,MiX))","AREA(Src)")
            pos=bad.index("AREA(Src)")+5
            self.check_diagnostics(bad,[("semantic.property.virtual_geometry","error",pos,pos+3)])
            bad=src.replace("AREA(Src)","NIPROPERTY(Src,MiX,1)")
            pos=bad.index("NIPROPERTY(Src")+11
            self.check_diagnostics(bad,[("semantic.property.net_index","error",pos,pos+3)])
        expr="MAX(\n#IFDEF_EXP $Mode 2\n1\n#ELSE\n4\n#ENDIF\n,2)"
        t,_=self.trees(BASE+"P="+NET+" Wire [p="+expr+"]")
        c=t.statements[-1].expression.modifiers[0].expression.args[0]
        self.assertEqual((c.directive,c.name,c.value),("#IFDEF_EXP","$Mode","2"))
        for middle in ("#IFDEF Mode\n1\n#ENDIF", "#IFDEF Mode\n1\n#ELSE\n#ENDIF",
                       "#IFDEF Mode\n1\n#ELSE\n2", "#IFDEF Mode\n1\n#ELSE\n2\n#ELSE\n3\n#ENDIF"):
            src=BASE+"P="+NET+" Wire [p=\n"+middle+"\n]\nFollowing { COPY Wire }"
            tree,ds=parse_with_diagnostics(src)
            self.assertTrue(ds)
            self.assertEqual(tree.statements[-1].name,"FOLLOWING")
            if os.getenv("SVRF_NATIVE_EXE"):
                self.native(src,"--strict","--summary",rc=1)

    def test_long_formula_roundtrip(self):
        predicate=" && ".join(["COUNT(Wire)"]*420)
        chain="COUNT(Via) ? 1 : "*300+"0"
        src=BASE+"P="+NET+" Wire Via [p=("+predicate+") ?\n#IFDEF Mode\n"+chain+"\n#ELSE\n8\n#ENDIF\n : 3]"
        t=parse(src,strict=True)
        for fmt in [SvrfPrinter().emit(t)]+([self.native(src,"--strict","--format").decode()] if os.getenv("SVRF_NATIVE_EXE") else []):
            self.assertTrue(t.structurally_equal(parse(fmt,strict=True)))
        self.check(src)

    def test_shared_analysis_formula(self):
        choice=("#IFDEF Mode\nAREA(Wire)\n#ELSE\n#IFNDEF Mode\nCOUNT(Wire)\n"
                "#ELSE\nCOUNT(Unreachable)\n#ENDIF\n#ENDIF")
        src=BASE+"Q=DFM ANALYZE Wire [\n"+choice+"\n]"
        tree,_=self.trees(src); self.check(src)
        f=tree.statements[-1].expression.modifiers[0]
        self.assertIsInstance(f,ast.AnalyzeFormula)
        self.assertIsInstance(f.expression,ast.DfmFormulaChoice)
        self.check(src.replace("AREA(Wire)","COUNT(Both)"),"semantic.analyze.measurement_layer","Both")

    def test_keyword_boundaries_and_recovery(self):
        for sep in (" ","\r\n"):
            for suffix in ("NET::Mask","NET:Mask","MERGE::Mask"):
                a,=self.trees("X=DFM PROPERTY"+sep+suffix+" [f=1]")[0].statements
                self.assertEqual((a.expression.op,a.expression.operands[0].name),("DFM PROPERTY",suffix.upper()))
            for tail in ("NET = COPY Wire","NET { COPY Wire }"):
                a,b=self.trees("N=DFM PROPERTY"+sep+tail)[0].statements
                self.assertEqual((a.expression.op,b.source_text),("DFM PROPERTY",tail))
            for head in WINDOWS:
                w,n=self.trees(head+" Wire"+sep+"Via AND Both")[0].statements
                self.assertEqual(([x.name for x in w.arguments],n.source_text),(["WIRE"],"Via AND Both"))
        for bad in (*WINDOWS,NET,NET+" Wire NODAL",NET+" Wire [q=1] DBU",NET+" Wire [q=]",
                    NET+" Wire [q=1] ABSOLUTE",NET+" Wire [q=1] !",NET+" Wire [q=COUNT(Wire,)]"):
            src=("" if bad in WINDOWS else "N=")+bad+"\nFollowing { COPY Wire }"
            t,d=parse_with_diagnostics(src)
            self.assertTrue(d,bad)
            n,r=t.statements
            self.assertIsInstance(n,ast.ErrorNode)
            self.assertEqual((r.name,r.start_offset),("FOLLOWING",src.index("Following")))
            if os.getenv("SVRF_NATIVE_EXE"):
                self.assertEqual(json.loads(self.native(src,"--ast")),json.loads(json.dumps(t.to_dict(False))))

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"external reference not configured")
    def test_marked_examples(self):
        green,blue=("COUNT","GREEN"),("COUNT","BLUE")
        def prop(layer):return ("PROPERTY",layer,("label","v"))
        fallback=("?:",(">",("COUNT","MP"),0),(":",prop("MP"),4.0))
        counts=[("count_green",green),("count_blue",blue)]
        expected=[
            [("BLUE GREEN",counts),("BLUE GREEN",[*counts,("product",("*",green,blue))])],
            [("M1M M2M",[("v",("FMAX",("MAX",prop("M1M"),-100),("MAX",prop("M2M"),-100)))]),
             ("M1 M2 MP",[("v",fallback)])],
            [("MP",[("v",fallback)])],
            [("M2 M1",[("M2_area",("AREA","M2")),("M1_area",("AREA","M1"))])]]
        prefixes=["LAYER blue 1\nLAYER green 2\n","","LAYER Wire 1\nMP="+NET+" Wire\n",
                  "LAYER M1 1\nLAYER M2 2\nLAYER V1 3\n"]
        counts_by_topic={}
        for head,blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if head not in (NET,*WINDOWS):continue
            counts_by_topic[head]=len(blocks)
            for j,src in enumerate(blocks):
                with self.subTest(head=head,example=j+1):
                    tree,_=self.trees(src)
                    if head==NET:
                        self.check(prefixes[j]+src)
                        ops=[n for n in tree.walk() if getattr(n,"op",None)==NET]
                        self.assertEqual(len(ops),len(expected[j]))
                        for n,(layers,fields) in zip(ops,expected[j]):
                            self.assertEqual([x.name for x in n.operands],layers.split())
                            self.assertEqual([(f.name.value,formula(f.expression)) for f in n.modifiers],fields)
                            for f in n.modifiers:
                                self.assertEqual(f.source_text.lstrip()[0],"[")
                                self.assertEqual(f.name.source_text,f.name.value)
                                self.assertEqual((f.negated,f.absolute,f.tolerance),(False,False,None))
                                self.assertEqual([(c.op,c.value.value) for c in f.constraints],
                                                 [(">",8)] if f.name.value=="product" else [])
                        continue
                    self.check("LAYER marker 8\nLAYER layerA 9\n"+src)
                    rows=list(re.finditer(r"(?im)^(LAYOUT WIN(?:DOW|DEL) LAYER) (\w+)",src))
                    windows=[n for n in tree.statements if isinstance(n,ast.Directive) and " ".join(n.keywords) in WINDOWS]
                    self.assertTrue(rows)
                    self.assertEqual([(n.keywords,n.start_offset,n.end_offset,n.arguments[0].name,
                                       n.arguments[0].start_offset,n.arguments[0].end_offset,len(n.arguments)) for n in windows],
                                     [(m[1].upper().split(),*m.span(),m[2].upper(),*m.span(2),1) for m in rows])
        self.assertEqual(counts_by_topic,{NET:4,WINDOWS[0]:2,WINDOWS[1]:3})
