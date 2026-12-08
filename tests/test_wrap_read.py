import unittest
from itertools import permutations, product

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class WrapReadTests(unittest.TestCase):
    dims = ("WIDTH .2", "RECTLENGTH MAX", "ANCHORSPACE 1", "STEP 2")

    def tree(self, src):
        t=parse(src,strict=True)
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t),strict=True)))
        return t

    def test_unordered_wrap_fields(self):
        for mode,sep in product(("1d v","2D L","ANCHOR_EDGES E F 45_also"),(" ","\n")):
            for fields in permutations((mode,*self.dims)):
                body=sep.join(("DFM","Wrap","A","3",*fields))
                op=self.tree("X = "+body+"\nTail { COPY X }").statements[0].expression
                self.assertEqual((op.op,op.source_text,op.constraints),("DFM WRAP",body,[]))
                self.assertEqual([(a.source_text,type(a)) for a in op.operands],[("A",ast.LayerRef),("3",ast.NumberLiteral)])
                self.assertEqual([f.source_text for f in op.modifiers],list(fields))
                field=op.modifiers[fields.index(mode)]
                self.assertEqual(field.arguments[-1].kind,{"1d v":"VERTICAL","2D L":"LONG"}.get(mode,"45_ALSO"))
                self.assertEqual(field.arguments[-1].source_text,mode.split()[-1])

    def test_wrap_numeric_and_layer_roles(self):
        base="LAYER W 1\nLAYER Z 2\nE = W INSIDE EDGE Z\nVARIABLE gap 0\n"
        def check(expr,expected):
            src=base+"Out = DFM WRAP "+expr+"\nTail { COPY Out }"
            self.tree(src)
            ds=validate_svrf(src,strict=True,follow_includes=False).diagnostics
            self.assertCountEqual([(d.code,src[d.start_offset:d.end_offset]) for d in ds],expected)
        check("W 3 ANCHOR_EDGES E E 45_ONLY WIDTH 1 RECTLENGTH MAX ANCHORSPACE 1 STEP 2 BLOCK 0 Z",[])
        check("E 3 ANCHOR_EDGES W E WIDTH 1 RECTLENGTH 1 ANCHORSPACE 1 2 STEP gap BLOCK (-1) E",
              [("semantic.wrap.layer_kind","E"),("semantic.wrap.layer_kind","W"),("semantic.wrap.layer_kind","E"),
               ("semantic.wrap.end_space","1"),("semantic.wrap.spacing","gap"),("semantic.wrap.block_distance","(-1)")])
        for axis in ("H","v","Horizontal","VERTICAL"):
            check("W 3 1D "+axis+" WIDTH .2 RECTLENGTH 4 ANCHORSPACE 5 -2 STEP 1 2 MINANCHOR 0 MINLENGTH 0 MINGAP 1",[])
        for mode in ("L","s","LONG","SHORT"):
            check("W 1 WIDTH .2 2D "+mode+" RECTLENGTH MAX ANCHORSPACE 2 STEP 2 EXTEND BY .5 CORNER EMPTY CONFLICT CENTER DISTRIBUTE 1",
                  [("semantic.wrap.distribute","1")])
        check("W 1 1D H WIDTH .2 RECTLENGTH 1 ANCHORSPACE 5 (-2) STEP 2",[("semantic.wrap.spacing","(-2)")])
        check("W 1 1D H WIDTH .2 RECTLENGTH 1 ANCHORSPACE 3 STEP 2 BLOCK gap Missing",
              [("semantic.reference.undefined","Missing")])
        for corner,conflict in product(("OVERLAP","BALANCED","EMPTY"),("DEFAULT","CENTER","REMOVE")):
            src="DFM WRAP W 2 2D H WIDTH 1 RECTLENGTH MAX ANCHORSPACE 1 STEP 1 CORNER "+corner+" CONFLICT "+conflict
            op=self.tree(src).statements[0]
            self.assertEqual([f.arguments[0].kind for f in op.modifiers[-2:]],[corner,conflict])

    def test_read_mappings(self):
        for typ,sep in product(("NuMbEr","Vector","STRING","vstring"),(" ","\n","\r\n")):
            for prefix in ("", "23"+sep, "(2 + 3)"+sep, "Attr"+sep):
                for spelling, name in (('"nEt"',"nEt"),("Mixed.prop","Mixed.prop"),('"Case Name"',"Case Name")):
                    row=sep.join(("Property",typ,prefix+spelling))
                    src="VARIABLE Attr 7\nLAYER W 1\nX = DFM"+sep+"READ W"+sep+row+"\nPROPERTY NUMBER x\nR { COPY X }"
                    tree=self.tree(src)
                    op=tree.statements[2].expression
                    self.assertEqual((op.op,len(op.operands),op.operands[0].name,len(op.modifiers)),("DFM READ",1,"W",2))
                    f,last=op.modifiers
                    self.assertEqual((f.kind,f.source_text,f.arguments[0].kind,f.arguments[0].source_text),
                                     ("PROPERTY",row,typ.upper(),typ))
                    self.assertEqual((f.arguments[-1].value,f.arguments[-1].source_text,last.arguments[-1].value),
                                     (name,spelling,"x"))
                    self.assertEqual(len(f.arguments),3 if prefix else 2)
                    self.assertFalse(validate_svrf(src,strict=True,follow_includes=False).diagnostics)
        for name in ("Mixed-case","Ns::MiX",'"123"'):
            op=self.tree("Out = DFM READ 17 PROPERTY STRING "+name+" PROPERTY NUMBER (Attr + 2) otherName").statements[0].expression
            self.assertEqual((op.modifiers[0].arguments[-1].value,op.modifiers[1].arguments[1].op),(name.strip('"'),"+"))

    def test_read_original_and_conditional_layers(self):
        def codes(src,strict=True):
            return [(d.code,d.severity,src[d.start_offset:d.end_offset])
                    for d in validate_svrf(src,strict=strict,follow_includes=False).diagnostics]
        for layer,tail in (("W",[]),("2",[]),("D",["D"]),("(COPY W)",["(COPY W)"]),("(AREA())",["(AREA())"])):
            src="LAYER W 1\nD = COPY W\nOut = DFM READ "+layer+' PROPERTY VSTRING "NET"'
            self.assertEqual(codes(src),[("semantic.dfm_read.original_layer","error",x) for x in tail])
        for layer,valid in (("0",True),("+2",True),("1048575",True),("-1",False),("(-1)",False),
                            ("1.5",False),("(+1.5)",False),("1048576",False)):
            src="Out = DFM READ "+layer+" PROPERTY STRING n"
            self.tree(src)
            self.assertEqual(codes(src),[] if valid else [("semantic.dfm_read.layer_number","error",layer)])
        src="LAYER W 1\n#IFDEF Mode\nD = COPY W\n#ELSE\nLAYER D 2\n#ENDIF\nOut = DFM READ D PROPERTY STRING x"
        for strict in (True,False):
            self.assertEqual(codes(src,strict),[("semantic.dfm_read.original_layer","error" if strict else "warning","D")])
        src="LAYER W 1\nX = DFM READ W PROPERTY NUMBER MissingAttr MiXeD"
        self.assertEqual(codes(src),[("semantic.reference.scalar_undefined","error","MissingAttr")])

    def test_measurement_base_spans(self):
        for expr, bound in (("LENGTH A > 1", "> 1"), ("A LENGTH > 1", "> 1"), ("LENGTH >= 1 A", ">= 1")):
            v=self.tree("X = "+expr).statements[0].expression
            self.assertEqual((v.operands[0].source_text,v.constraints[0].source_text,v.source_text),("A",bound,expr))
        scalar=self.tree("X = AREA() > 1").statements[0].expression
        self.assertEqual((scalar.expr.source_text,scalar.source_text),("AREA()","AREA() > 1"))

    def test_boundaries_wrappers_and_recovery(self):
        w="DFM WRAP A 2 "+" ".join(self.dims)+" 1D H"
        for expr,word in ((w,"STEP"),(w,"WRAP"),("DFM READ A PROPERTY STRING p","PROPERTY")):
            for tail in (" = A"," { COPY A }"):
                x,y=self.tree("X = "+expr+"\n"+word+tail).statements
                self.assertEqual(y.source_text,word+tail)
            op,d=self.tree("R { "+expr+"\n"+word+" OR A }").statements[0].body
            self.assertEqual((op.op,d.op),(expr.split(" A")[0],"OR"))
        for expr in ("DFM WRAP A 2 WIDTH 1", w+" 2D H",w+" WIDTH 3", w.replace("1D H","1D S"),
                     w+" BLOCK 1", w+" CORNER CENTER", w+" 45_ONLY", w+" EXTEND NOHCELLS",
                     "DFM READ A","DFM READ A PROPERTY","DFM READ A PROPERTY BOGUS foo",
                     "DFM READ A PROPERTY STRING 22","DFM READ A PROPERTY STRING NET",
                     w+" 9","DFM READ A PROPERTY NUMBER 2 MiX 9",w.replace("STEP 2","STEP 1 2 3")):
            src="Broken = "+expr+"\nKeep = A\nTail { COPY Keep }"
            with self.subTest(expr=expr),self.assertRaises(ParseError):
                parse(src,strict=True)
            t,ds=parse_with_diagnostics(src)
            self.assertEqual((len(ds),[n.name for n in t.statements[1:]]),(1,["KEEP","TAIL"]))
        for wrapper in ("ENCRYPT","DECRYPT"):
            t=self.tree("#"+wrapper+"\nX = "+w+"\nY = DFM READ A\nPROPERTY STRING testName\n#ENDCRYPT")
            self.assertEqual([n.expression.op for n in t.statements[0].body],["DFM WRAP","DFM READ"])
        tvf=self.tree('#!tvf\ntvf::VERBATIM {X = DFM READ A}; # comment\ntvf::VERBATIM {PROPERTY STRING MiX}')
        self.assertEqual(tvf.statements[0].body[0].expression.modifiers[0].arguments[-1].source_text,"MiX")
