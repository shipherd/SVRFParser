import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class TextMergeTests(unittest.TestCase):
    def tree(self, src):
        tree=parse(src,strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree),strict=True)))
        return tree

    def check(self,src,expected=(),strict=True):
        self.tree(src)
        ds=validate_svrf(src,strict=strict,follow_includes=False).diagnostics
        self.assertCountEqual([(d.code,src[d.start_offset:d.end_offset]) for d in ds],expected)
        return ds

    def test_text_field_roles_and_exact_spans(self):
        for sep in (" ","\n","\r\n"):
            for words in (("sTrInG",),("NUMBER",),("inValid","nUmBeR")):
                for primary,label in ((False,"MiX.Name"),(True,'"nEt"'),(True,"Ns::Case-id"),(False,'"123"')):
                    prefix=("Primary","Only") if primary else ()
                    row=sep.join(("DFM","Text","7",*prefix,"Property",*words,label))
                    op=self.tree("R { "+row+" }").statements[0].body[0]
                    self.assertEqual((op.op,op.source_text,len(op.operands),op.operands[0].value),
                                     ("DFM TEXT",row,1,7))
                    self.assertEqual(len(op.modifiers),1+primary)
                    if primary:
                        f=op.modifiers[0]
                        self.assertEqual((f.kind,f.arguments,f.source_text),("PRIMARY ONLY",[],sep.join(prefix)))
                    f=op.modifiers[-1]
                    k,v=f.arguments
                    self.assertEqual((f.kind,f.source_text,k.kind,k.source_text,v.value,v.source_text),
                                     ("PROPERTY",sep.join(("Property",*words,label))," ".join(words).upper(),
                                      sep.join(words),label.strip('"'),label))
                    self.assertIsInstance(v,ast.StringLiteral)

    def test_text_original_input_and_numbers(self):
        base="LAYER Metal 1\nD = COPY Metal\nX = DFM TEXT "
        for layer,code in (("0",None),("+2",None),("1048575",None),("1048576","layer_number"),
                           ("(-2)","layer_number"),("1.25","layer_number"),("Metal",None),
                           ("D","original_layer"),("(COPY Metal)","original_layer")):
            self.check(base+layer+" PROPERTY NUMBER myAttr",[] if code is None else [("semantic.dfm_text."+code,layer)])
        branches="#IFDEF Flag\nLAYER Local 1\n#ELSE\nLocal=COPY 2\n#ENDIF\n"
        for strict in (False,True):
            ds=self.check(branches+"X=DFM TEXT Local PROPERTY STRING myAttr",
                          [("semantic.dfm_text.original_layer","Local")],strict)
            self.assertEqual(ds[0].severity,"error" if strict else "warning")

    def test_merge_fields_and_formulas(self):
        base='LAYER A 1\nLAYER B 2\nU=DFM TEXT A PROPERTY STRING MiX\n'
        for sep in (" ","\n","\r\n"):
            src=base+"Out = "+sep.join(("DFM","PROPERTY","MERGE","U","A","B","abut","also","MULTI","Exact",
                                        '[+Name=SPROPERTY(U,"MiX",1)]','!','>=','0','<=','3','ABSOLUTE','.25',
                                        '[-=SPROPERTY_REF(+Name)]'))
            self.check(src)
            op=self.tree(src).statements[-1].expression
            self.assertEqual([x.name for x in op.operands],["U","A","B"])
            self.assertEqual([f.kind for f in op.modifiers[:-2]],["ABUT ALSO","MULTI","EXACT"])
            f,g=op.modifiers[-2:]
            self.assertIsInstance(f,ast.DfmPropertyDefinition)
            self.assertEqual((f.name.value,f.negated,f.absolute,f.tolerance.value),("+Name",True,True,.25))
            self.assertEqual([x.op for x in f.constraints],[">=","<="])
            self.assertEqual([(n.source_text,type(n)) for n in f.expression.args],
                             [("U",ast.LayerRef),('"MiX"',ast.StringLiteral),("1",ast.NumberLiteral)])
            self.assertEqual((g.name.value,g.expression.args[0].value),("-","+Name"))
        for tail,expected in (("",[]),(" ABUT ALSO EXACT",[]),(" NOMULTI MULTI",[("semantic.property.option","MULTI")]),
                              (" EXACT EXACT",[("semantic.property.option","EXACT")]),
                              (" [p=AREA(B)]",[("semantic.property.input","B")]),
                              (" [low=1] [x=PROPERTY_REF(LOW)]",[("semantic.property.reference","LOW")]),
                              (" [x=SPROPERTY(U)]",[("semantic.property.arity","SPROPERTY(U)")])):
            self.check(base+"X=DFM PROPERTY MERGE U A"+tail,expected)
        for follow in ("Tail=A","Q { COPY A }","X OR A"):
            body="DFM PROPERTY MERGE U\nA\nB\n"+follow
            if follow.startswith("Q {"):
                a,b=self.tree("Out="+body).statements
            else:
                a,b=self.tree("R { "+body+" }").statements[0].body
            op=a.expression if isinstance(a,ast.LayerAssignment) else a
            self.assertEqual([layer.name for layer in op.operands],["U","A","B"])
            self.assertEqual(b.source_text,follow)

    def test_only_provable_layer_states(self):
        base="LAYER A 1\nLAYER B 2\n"
        code="semantic.property.unmerged"
        for expression,merged in (("A",True),("A OR B",True),("DFM COPY A REGION",True),
                                  ("DFM READ A PROPERTY NUMBER MiX",False),("DFM TEXT A PROPERTY STRING MiX",False),
                                  ("DFM COPY A UNMERGED",False),("DFM COPY A REGION UNMERGED",False),
                                  ("DFM PROPERTY A UNMERGED [q=1]",False)):
            self.check(base+"U="+expression+"\nAlias=COPY U\nY=DFM PROPERTY MERGE Alias A",
                       [(code,"Alias")] if merged else [])
        self.check(base+"E=A INSIDE EDGE B\nY=DFM PROPERTY MERGE E",[("semantic.property.layer_kind","E")])
        self.check(base+"U=DFM COPY A REGION UNMERGED\nM=DFM PROPERTY MERGE U A\nY=DFM PROPERTY MERGE M",[(code,"M")])
        self.check(base+"Y=DFM PROPERTY MERGE 7 9",[(code,"7")])
        self.check(base+"Y=DFM PROPERTY MERGE A Future\nFuture=DFM TEXT B PROPERTY STRING Later")
        self.check(base+"DMACRO Example A { Y=DFM PROPERTY MERGE A }")
        self.check(base+"[PROPERTY A\n Y=DFM PROPERTY MERGE A\n]")
        self.check("LAYER D 17\n[PROPERTY ValueName\n Y=DFM PROPERTY MERGE D\n]")
        for second,expected in (("LAYER U 3",[(code,"U")]),("U=DFM COPY A UNMERGED",[])):
            self.check(base+"#IFDEF Switch\nLAYER U 4\n#ELSE\n"+second+"\n#ENDIF\nY=DFM PROPERTY MERGE U",expected)

    def test_boundaries_and_recovery(self):
        text="DFM TEXT A PROPERTY STRING LabelOne"
        merge="DFM PROPERTY MERGE A EXACT [ValueOne=1]"
        for expr,word in ((text,"PRIMARY"),(text,"PROPERTY"),(merge,"MERGE"),(merge,"EXACT")):
            for sep in (" ","\n"):
                for suffix in (" = A"," { COPY A }"):
                    a,b=self.tree("X = "+expr+sep+word+suffix).statements
                    self.assertEqual((a.expression.source_text,b.source_text),(expr,word+suffix))
            a,b=self.tree("R { "+expr+"\n"+word+" OR B }").statements[0].body
            alone,=self.tree("R { "+word+" OR B }").statements[0].body
            self.assertEqual(a.source_text,expr)
            self.assertTrue(b.structurally_equal(alone))
        for bad in ("DFM TEXT","DFM TEXT A","DFM TEXT A PRIMARY PROPERTY STRING nameOne",
                    "DFM TEXT A PROPERTY","DFM TEXT A PROPERTY INVALID STRING n",
                    "DFM TEXT A PROPERTY VECTOR n","DFM TEXT A PROPERTY STRING",
                    "DFM TEXT A PROPERTY STRING 42",'DFM TEXT A PROPERTY STRING ""',
                    text+" PRIMARY ONLY",text+" 3",text+" Spurious","DFM PROPERTY MERGE",
                    "DFM PROPERTY MERGE EXACT","DFM PROPERTY MERGE A OVERLAP","DFM PROPERTY MERGE A ABUT",
                    merge+" NOMULTI",merge+" Spare"):
            with self.subTest(bad=bad):
                src="Broken="+bad+"\nKeep=A\nTail { COPY Keep }"
                with self.assertRaises(ParseError):
                    parse(src,strict=True)
                tree,ds=parse_with_diagnostics(src)
                self.assertEqual((len(ds),[n.name for n in tree.statements[1:]]),(1,["KEEP","TAIL"]))
        for wrapper in ("ENCRYPT","DECRYPT"):
            src="#"+wrapper+"\nX="+text+"\nY="+merge+"\n#ENDCRYPT"
            self.assertEqual([n.expression.op for n in self.tree(src).statements[0].body],["DFM TEXT","DFM PROPERTY MERGE"])
