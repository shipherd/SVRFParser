import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class OffgridTests(unittest.TestCase):
    def checked(self, src):
        tree = parse(src, strict=True)
        formatted = SvrfPrinter().emit(tree)
        self.assertTrue(tree.structurally_equal(parse(formatted, strict=True)), formatted)
        return tree.statements

    def findings(self, src, strict=True):
        return [(d.code, d.severity, src[d.start_offset:d.end_offset]) for d in
                validate_svrf(src, strict=strict, follow_includes=False).diagnostics]

    def test_resolution_subtraction_is_not_a_signed_second_axis(self):
        for fields, two in (("3 -1",False),("3 (-1)",True),("3 (-Step)",True)):
            src = "LAYER Wire 1\nVARIABLE Step 1\nX = OFFGRID Wire "+fields
            op = self.checked(src)[-1].expression
            self.assertEqual(len(op.operands), 3 if two else 2)
            if two:
                self.assertEqual(op.operands[2].source_text, fields[2:])
                self.assertEqual(self.findings(src), [("semantic.offgrid.resolution","error",fields[2:])])
            else:
                self.assertEqual((op.operands[1].op,op.operands[1].source_text), ("-","3 -1"))
                self.assertFalse(self.findings(src))

    def test_ordered_offsets_modes_and_nested_operands(self):
        for sep in (" ", "\n"):
            fields = ("OFFGRID","(W INSIDE EDGE M)","3","4","CENTERS","INSIDE","OF","LAYER",'"Zone"',"ABSOLUTE",
                      "OFFSET","(-3)","(0 - 5)","INSIDE","BY","2","OFFSET","OUTSIDE","BY","5","HINT")
            src = 'LAYER W 1\nLAYER M 2\nLAYER Zone 3\nX = '+sep.join(fields)
            op = self.checked(src)[-1].expression
            self.assertEqual(op.source_text, sep.join(fields))
            center, mask, a, b, hint = op.modifiers
            self.assertEqual([m.kind for m in op.modifiers], ["CENTERS","INSIDE OF LAYER","OFFSET","OFFSET","HINT"])
            self.assertEqual((mask.arguments[0].value,mask.arguments[0].source_text,mask.arguments[1].source_text),
                             ("Zone",'"Zone"',"ABSOLUTE"))
            self.assertEqual([v.source_text for v in a.arguments], ["(-3)","(0 - 5)",sep.join(("INSIDE","BY","2"))])
            self.assertEqual((b.arguments[0].kind,b.arguments[0].arguments[0].value), ("OUTSIDE BY",5))
            self.assertFalse(self.findings(src))

    def test_bare_infix_and_keyword_names_remain_independent(self):
        first, mask, rule = self.checked("X = OFFGRID DIRECTIONAL::Wire 2 INSIDE OF LAYER Lib::Mask\n"
                                         "REGION = W\nHINT:Check { OFFGRID W 2 INSIDE M }")
        self.assertEqual((first.expression.operands[0].name,mask.name,rule.name), ("DIRECTIONAL::WIRE","REGION","HINT:CHECK"))
        restriction, = first.expression.modifiers
        self.assertEqual(len(restriction.arguments), 1)
        outer, = rule.body
        self.assertEqual((outer.op, outer.left.op, outer.right.name), ("INSIDE","OFFGRID","M"))
        rule, = self.checked("R {\nOFFGRID W 2 REGION\nNext AND M\n}")
        self.assertEqual([x.op for x in rule.body], ["OFFGRID","AND"])
        rule, = self.checked("R { OFFGRID DIRECTIONAL W INSIDE OF LAYER M LEFT 1 2 }")
        self.assertEqual(rule.body[0].op,"OFFGRID DIRECTIONAL")
        directive, = self.checked("SNAP OFFGRID YES")
        self.assertIsInstance(directive, ast.Directive)

    def test_numeric_constraints_and_geometry_types(self):
        prefix = "LAYER W 1\nLAYER B 2\nE = W INSIDE EDGE B\nVARIABLE Bad 0\nX = OFFGRID "
        for tail, code, site in (("W 0","resolution","0"), ("W 2.5","resolution","2.5"),
                ("W Bad","resolution","Bad"), ("W 3 REGION 0","region","0"), ("W 2 OFFSET 3 4.5","offset","4.5"),
                ("E 2 OFFSET OUTSIDE BY Bad","offset","Bad"), ("W 1 CENTERS EDGE","layer_kind","EDGE"),
                ("W 1 EDGE CENTERS","layer_kind","CENTERS"), ("E 1 REGION","layer_kind","REGION"),
                ("W 1 OFFSET INSIDE BY 3","layer_kind","INSIDE BY 3"), ("W 2 INSIDE OF LAYER E","layer_kind","E"),
                ("W 1 EDGE REGION 1","option","REGION 1"), ("W 1 REGION HINT","option","HINT"),
                ("W 2 CENTERS CENTERS","option","CENTERS")):
            with self.subTest(tail=tail):
                self.assertEqual(self.findings(prefix+tail), [("semantic.offgrid."+code,"error",site)])
        for tail in ("E 1 CENTERS EDGE", "E 1 REGION 0.25 CENTERS", "W 2 OFFSET (-2) 0 OFFSET 1 2",
                     "E 1 OFFSET (-1) 0 INSIDE BY 2 OFFSET OUTSIDE BY 1", "W (0.29 * 100)"):
            self.assertFalse(self.findings(prefix+tail))
        for strict in (False,True):
            findings=self.findings(prefix+'W 1 INSIDE OF LAYER "MissingMask" RELATIVE',strict)
            self.assertEqual(findings,[("semantic.reference.undefined","error" if strict else "warning",'"MissingMask"')])

    def test_alternatives_must_agree_before_issuing_a_type_or_value_error(self):
        src = ("LAYER W 1\nLAYER B 2\n#IFDEF SWITCH\nE = W INSIDE EDGE B\nVARIABLE Grid 0\n"
               "#ELSE\nLAYER E 4\nVARIABLE Grid 1\n#ENDIF\nX = OFFGRID E Grid EDGE CENTERS")
        self.assertFalse(self.findings(src))
        same = src.replace("LAYER E 4","E = W OUTSIDE EDGE B").replace("VARIABLE Grid 1","VARIABLE Grid 0")
        self.assertEqual(self.findings(same),[("semantic.offgrid.resolution","error","Grid")])
        self.assertFalse(self.findings("LAYER W 1\nVARIABLE Grid 0\nDMACRO Test Grid { OFFGRID W Grid }"))

    def test_default_error_output_is_not_polygon_or_edge_input(self):
        prefix="LAYER W 1\nBad = OFFGRID W 2 HINT\n"
        for tail in ("Bad 1", "W 1 INSIDE OF LAYER Bad"):
            self.assertEqual(self.findings(prefix+"X = OFFGRID "+tail),[("semantic.offgrid.layer_kind","error","Bad")])
        self.assertEqual(self.findings("X = OFFGRID 10 2 CENTERS EDGE"),[("semantic.offgrid.layer_kind","error","EDGE")])
        self.assertFalse(self.findings("LAYER W 1\nVARIABLE Grid 0.29 * 100\nX = OFFGRID W Grid"))

    def test_only_layer_fields_transmit_connectivity_dependence(self):
        prefix="LAYER W 1\nMask = NET W rail\n"
        grid="X = OFFGRID W 2 INSIDE OF LAYER Mask REGION\nCONNECT X"
        self.assertEqual(self.findings(prefix+grid),[("semantic.connect.dependent_layer","error","X")])
        self.assertFalse(self.findings("LAYER W 1\nVARIABLE Pitch 2\nX = OFFGRID W Pitch REGION\nCONNECT X"))

    def test_malformed_fields_stop_before_the_next_definition(self):
        for tail in ("", "W", "W 1 2 3", "W 1 OFFSET", "W 1 OFFSET 3", "W 1 OFFSET -3 2",
                     "W 1 OFFSET OUTSIDE BY", "W 1 INSIDE OF", "W 1 INSIDE OF LAYER", "W 1 ABSOLUTE",
                     "W 1 INSIDE OF LAYER B RELATIVE ABSOLUTE", "W 1 OFFSET INSIDE BY 2 OUTSIDE BY 3"):
            with self.subTest(tail=tail):
                src="R {\nX = OFFGRID "+tail+"\nNext = Z\n}"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, ds=parse_with_diagnostics(src)
                self.assertTrue(ds)
                self.assertEqual(tree.statements[0].body[-1].name,"NEXT")
