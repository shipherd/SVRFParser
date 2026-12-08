import unittest
from itertools import permutations, product

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class PushTests(unittest.TestCase):
    def tree(self, source):
        root = parse(source, strict=True)
        self.assertTrue(root.structurally_equal(parse(SvrfPrinter().emit(root), strict=True)))
        return root

    def test_permuted_fields_and_physical_sites(self):
        for mode, sep in product(("light", "MEDIUM"), (" ", "\n")):
            for chunks in permutations(("Push", "Src", "locate Dst", mode, "NoHcells")):
                expr = sep.join(chunks)
                source = "Out = "+expr+"\nTail { COPY Out }"
                op = self.tree(source).statements[0].expression
                self.assertEqual((op.op,op.source_text,op.constraints),("PUSH",expr,[]))
                src, = op.operands
                self.assertEqual((src.name,src.source_text),("SRC","Src"))
                spec = [c for c in chunks if c not in {"Push","Src"}]
                self.assertEqual([op.modifier_site(i).source_text for i in range(len(spec))],spec)
                self.assertEqual([k if isinstance(k,str) else k.kind for k in op.modifiers],
                                 [c.split()[0].upper() for c in spec])
                locate, = [f for f in op.modifiers if isinstance(f,ast.GeometryOption)]
                target, = locate.arguments
                self.assertEqual((locate.kind,target.name,target.source_text),("LOCATE","DST","Dst"))

    def test_input_and_locate_targets_are_distinct(self):
        for spelling, typ, key in (("Area",ast.LayerRef,"AREA"),('"Case Layer"',ast.StringLiteral,"Case Layer"),
                                   ("9",ast.NumberLiteral,9),("ns::LOCATE",ast.LayerRef,"NS::LOCATE"),
                                   ("$Chosen",ast.LayerRef,"$CHOSEN"),('"MEDIUM"',ast.StringLiteral,"MEDIUM")):
            for nl in (" ", "\r\n", "\r"):
                source="X = PUSH (A OR B) LOCATE"+nl+spelling+"\nNext { COPY X }"
                op=self.tree(source).statements[0].expression
                target,=op.modifiers[0].arguments
                self.assertEqual((type(target),getattr(target,"name",getattr(target,"value",None)),target.source_text),
                                 (typ,key,spelling))
                self.assertEqual((len(op.operands),op.operands[0].op), (1,"OR"))
        for s in ("PUSH (A OR B)","(A OR B) PUSH","PUSH\n(A OR B)"):
            expr=self.tree("X = "+s).statements[0].expression
            self.assertEqual((type(expr),expr.op,expr.operand.op),(ast.UnaryOp,"PUSH","OR"))
        for s in ("PUSH MEDIUM (A OR B)", "PUSH (A OR B) MEDIUM", "(A OR B) PUSH MEDIUM"):
            expr=self.tree("X = "+s).statements[0].expression
            self.assertEqual((type(expr),expr.modifiers,expr.operands[0].op),(ast.DRCOp,["MEDIUM"],"OR"))

    def test_nested_inputs_and_standalone_reordering(self):
        for input_expr in ("PUSH A", "COPY (PUSH A)", "PUSH A LOCATE B"):
            for outer in ("MEDIUM", "LOCATE (COPY B)", "LOCATE C NOHCELLS"):
                op=self.tree("X = PUSH ("+input_expr+") "+outer).statements[0].expression
                self.assertEqual((op.op,op.operands[0].op),("PUSH",input_expr.split()[0]))
        for sep in (" ", "\n"):
            for words in (("LIGHT","A","PUSH"),("LOCATE T","A","PUSH"),("A","PUSH","LOCATE T")):
                for lhs,rhs in (("",""),("R { "," }"),("X = ","")):
                    self.tree(lhs+sep.join(words)+rhs)

    def test_primary_and_scope_boundaries(self):
        for name in ("PUSH","LOCATE","MEDIUM","NOHCELLS","PUSH::check"):
            for tail in (" = A", " { COPY A }"):
                src="Out = PUSH X LOCATE Target\n"+name+tail
                first,following=self.tree(src).statements
                self.assertEqual((first.expression.op,following.source_text),("PUSH",name+tail))
        for following in ("PUSH B","PUSH MEDIUM (B OR C)", "PUSH LOCATE T B"):
            src="R { COPY A\n"+following+" }"
            a,b=self.tree(src).statements[0].body
            self.assertEqual((a.op,b.op),("COPY","PUSH"))
        for form in ("A PUSH LOCATE T", "A PUSH LOCATE ns::T","A PUSH LOCATE\nArea","PUSH A LOCATE\nArea"):
            for following in ("COPY B","PUSH B"):
                a,b=self.tree("R { "+form+"\n"+following+" }").statements[0].body
                self.assertEqual((a.op,b.op,a.modifiers[0].arguments[0].name),
                                 ("PUSH",following.split()[0],form.split()[-1].upper()))
        for sep in (" ", "\n"):
            src="Out = A"+sep+"PUSH CELL SomeCells\nNext = B"
            a,d,b=self.tree(src).statements
            self.assertEqual((a.expression.name,d.keywords,b.name),("A",["PUSH","CELL"],"NEXT"))
        src="R { PUSH A LOCATE T\nLIGHT OR B }"
        a,b=self.tree(src).statements[0].body
        self.assertEqual((a.op,b.op,b.left.name),("PUSH","OR","LIGHT"))
        op=self.tree("Out = A PUSH LOCATE T OR B").statements[0].expression
        self.assertEqual((op.op,op.left.op,op.left.modifiers[0].arguments[0].name),("OR","PUSH","T"))

    def test_conflicts_and_missing_targets_recover(self):
        for expr in ("PUSH", "PUSH LIGHT", "PUSH LOCATE T", "PUSH A LOCATE",
                     "PUSH A LOCATE NOHCELLS", "PUSH A LIGHT MEDIUM", "PUSH A NOHCELLS NOHCELLS",
                     "PUSH A LOCATE T LOCATE U"):
            src="Broken = "+expr+"\nKeep = A\nTail { COPY Keep }"
            with self.subTest(expr=expr),self.assertRaises(ParseError):
                parse(src,strict=True)
            tree,ds=parse_with_diagnostics(src)
            self.assertEqual(([type(x) for x in tree.statements],len(ds),tree.statements[1].name),
                             ([ast.ErrorNode,ast.LayerAssignment,ast.RuleCheckBlock],1,"KEEP"))
        for tail in ("COPY B","Other OR C","LOCATE::following = C"):
            s="R { PUSH A LOCATE\n"+tail+"\n}"
            tree,ds=parse_with_diagnostics(s)
            self.assertEqual((len(ds),[v.source_text for v in tree.statements[0].body[1:]]),(1,[tail]))

    def test_target_scope_and_input_kind(self):
        defs="LAYER W 1\nLAYER Z 2\nE = W INSIDE EDGE Z\nBad = OFFGRID W 1\n"
        for s,expect in (("PUSH E",["E"]),("PUSH Bad NOHCELLS",["Bad"]),("E PUSH LOCATE Z",["E"]),
                         ("PUSH (W INSIDE EDGE Z) LOCATE Z",["(W INSIDE EDGE Z)"]),
                         ("PUSH W LOCATE E",[])):
            source=defs+"R { "+s+" }"
            ds=validate_svrf(source,strict=True,follow_includes=False).diagnostics
            self.assertEqual([(d.code,source[d.start_offset:d.end_offset]) for d in ds],
                             [("semantic.push.layer_kind",site) for site in expect])
        for target in ("Missing",'"Missing"'):
            source=defs+"Out = PUSH W LOCATE "+target
            ds=validate_svrf(source,strict=True,follow_includes=False).diagnostics
            self.assertEqual([(d.code,source[d.start_offset:d.end_offset]) for d in ds],[("semantic.reference.undefined",target)])
        for s in ("PUSH W", "PUSH W LOCATE Z"):
            source=defs+"Out = "+s+"\nR { OFFGRID Out 1 EDGE CENTERS }"
            self.assertEqual([d.code for d in validate_svrf(source,follow_includes=False).diagnostics],["semantic.offgrid.layer_kind"])

    def test_wrappers_preserve_targets(self):
        for wrap in ("ENCRYPT","DECRYPT"):
            src="#"+wrap+"\nPushed = PUSH W\nLOCATE T NOHCELLS\n#ENDCRYPT\nTail = W"
            wrapper,following=self.tree(src).statements
            op=wrapper.body[0].expression
            self.assertEqual((wrapper.parse_status,op.modifiers[0].source_text,following.name),("plaintext","LOCATE T","TAIL"))
        script=self.tree("#!tvf\ntvf::VERBATIM {Out = PUSH W}; # outer\ntvf::VERBATIM {LOCATE T LIGHT}").statements[0]
        op=script.body[0].expression
        self.assertEqual((op.modifiers[0].source_text,op.modifier_site(1).source_text),("LOCATE T","LIGHT"))
