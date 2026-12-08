import unittest
from itertools import permutations, product

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class PitchTests(unittest.TestCase):
    defs = "LAYER Wire 3\nLAYER Mask 5\nVARIABLE Span 2\n"

    def tree(self, src):
        tree = parse(src, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        return tree

    def test_field_values_order_and_ranges_across_line_breaks(self):
        for direction, separators in product(("horizontal", "VERTICAL"), product((" ", "\n"), repeat=5)):
            pieces = ("DFM", "pItCh Wire", "Mask", "MINWIDTH (Span + 2)", "MINSPACE 5.75", direction)
            body = "".join(x+sep for x,sep in zip(pieces,separators)) + direction
            src = self.defs+"Out = "+body+"\nTail { COPY Out }"
            assignment, following = self.tree(src).statements[-2:]
            op = assignment.expression
            self.assertEqual((following.name,op.op,op.source_text,op.constraints),("TAIL","DFM PITCH",body,[]))
            self.assertEqual([(x.name,x.source_text) for x in op.operands],[("WIRE","Wire"),("MASK","Mask")])
            width,space,axis = op.modifiers
            self.assertEqual([f.source_text for f in op.modifiers],["MINWIDTH (Span + 2)","MINSPACE 5.75",direction])
            self.assertEqual((width.kind,width.arguments[0].op,width.arguments[0].source_text,
                              space.kind,space.arguments[0].value,axis.kind,axis.arguments),
                             ("MINWIDTH","+","(Span + 2)","MINSPACE",5.75,direction.upper(),[]))

    def test_scalar_and_layer_roles_are_independent(self):
        for fields in permutations(("MINWIDTH 0.25","MINSPACE Span","VERTICAL")):
            src = self.defs+'Out = DFM PITCH "Wire" Mask\n'+"\n".join(fields)
            op = self.tree(src).statements[-1].expression
            self.assertEqual([f.kind for f in op.modifiers],[s.split()[0] for s in fields])
            self.assertFalse(validate_svrf(src,strict=True,follow_includes=False).diagnostics)
        src = self.defs+'Out = DFM PITCH ns::MINWIDTH Mask MINWIDTH $Span MINSPACE 1 HORIZONTAL'
        op = self.tree(src).statements[-1].expression
        self.assertEqual((op.operands[0].source_text,op.modifiers[0].arguments[0].source_text),("ns::MINWIDTH","$Span"))

    def test_conclusive_layer_kinds_only(self):
        defs = self.defs+"EdgeOut = Wire INSIDE EDGE Mask\nErrOut = OFFGRID Wire 1\n"
        for layers, bad in (("EdgeOut Mask",["EdgeOut"]),("Wire ErrOut",["ErrOut"]),("EdgeOut ErrOut",["EdgeOut","ErrOut"]),
                            ("(Wire INSIDE EDGE Mask) Mask",["(Wire INSIDE EDGE Mask)"]),("Wire Mask",[])):
            src = defs+"Out = DFM PITCH "+layers+" MINWIDTH 2 MINSPACE 2 VERTICAL"
            ds = validate_svrf(src,strict=True,follow_includes=False).diagnostics
            self.assertEqual([(d.code,src[d.start_offset:d.end_offset]) for d in ds],
                             [("semantic.dfm_pitch.layer_kind",name) for name in bad])
        for yes,no,want in (("EdgeOut","Wire",0),("Wire INSIDE EDGE Mask","Wire INSIDE EDGE Mask",1)):
            src=(defs+"#IFDEF FLAG\nUsed = "+yes+"\n#ELSE\nUsed = "+no+"\n#ENDIF\n"
                 "Out = DFM PITCH Wire Used MINWIDTH 1 MINSPACE 2 VERTICAL")
            self.assertEqual(len([d for d in validate_svrf(src,follow_includes=False).diagnostics
                                  if d.code=="semantic.dfm_pitch.layer_kind"]),want)
        src=self.defs+"Out = DFM PITCH Wire Mask MINWIDTH Span MINSPACE 2 VERTICAL\nR { OFFGRID Out 1 EDGE CENTERS }"
        self.assertEqual([d.code for d in validate_svrf(src,strict=True,follow_includes=False).diagnostics],
                         ["semantic.offgrid.layer_kind"])

    def test_missing_or_conflicting_fields_preserve_following_statements(self):
        for tail in ("", "Wire", "Wire Mask", "Wire Mask Extra MINWIDTH 1 MINSPACE 2 VERTICAL",
                     "Wire Mask MINWIDTH", "Wire Mask MINWIDTH 1", "Wire Mask MINWIDTH 1 MINSPACE",
                     "Wire Mask MINWIDTH 1 MINSPACE 2", "Wire Mask MINWIDTH 1 VERTICAL",
                     "Wire Mask MINSPACE 2 VERTICAL", "Wire Mask MINWIDTH 1 MINWIDTH 2",
                     "Wire Mask MINWIDTH 1 MINSPACE 2 HORIZONTAL VERTICAL", 'Wire Mask MINWIDTH "12"'):
            src="Broken = DFM PITCH "+tail+"\nKeep = Wire\nTail { COPY Keep }"
            with self.subTest(tail=tail),self.assertRaises(ParseError):
                parse(src,strict=True)
            tree,ds=parse_with_diagnostics(src)
            self.assertEqual((len(ds),[type(n) for n in tree.statements],tree.statements[1].name),
                             (1,[ast.ErrorNode,ast.LayerAssignment,ast.RuleCheckBlock],"KEEP"))
        for nxt in ("MINWIDTH = Wire","HORIZONTAL { COPY Wire }","MINSPACE::later = Wire"):
            src="Broken = DFM PITCH Wire Mask MINWIDTH 3\n"+nxt
            tree,ds=parse_with_diagnostics(src)
            self.assertEqual((len(ds),len(tree.statements),tree.statements[-1].source_text),(1,2,nxt))

    def test_infix_and_logical_tvf_boundaries(self):
        base = "DFM PITCH Wire Mask MINWIDTH 2 MINSPACE 3"
        for sep in (" ", "\n"):
            expr=self.tree("Out = "+base+sep+"VERTICAL OR Mask").statements[0].expression
            self.assertEqual((expr.op,expr.left.op,expr.left.modifiers[-1].kind),("OR","DFM PITCH","VERTICAL"))
        for lhs in ("Wire", "HORIZONTAL"):
            op, following=self.tree("R { "+base+" VERTICAL\n"+lhs+" OR Mask }").statements[0].body
            self.assertEqual((op.op,following.op),("DFM PITCH","OR"))
        for tail in ("Wire", "Wire Mask MINWIDTH", "Wire Mask MINWIDTH 2 MINSPACE 3"):
            src="R { DFM PITCH "+tail+"\nWire OR Mask }"
            tree,ds=parse_with_diagnostics(src)
            self.assertEqual((len(ds),[type(n) for n in tree.statements[0].body]),(1,[ast.ErrorNode,ast.BinaryOp]))
        src="#!tvf\ntvf::VERBATIM {Out = DFM PITCH Wire Mask}; # outside\ntvf::VERBATIM {MINWIDTH 2 MINSPACE 3 VERTICAL}"
        op=self.tree(src).statements[0].body[0].expression
        self.assertEqual([f.source_text for f in op.modifiers],["MINWIDTH 2","MINSPACE 3","VERTICAL"])
