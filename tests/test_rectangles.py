"""Side, aspect and output fields belong to one rectangle selection."""
import tempfile
import unittest
from pathlib import Path

from svrf_parser import ast, parse, validate_svrf, validate_svrf_file
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class RectangleTests(unittest.TestCase):
    def tree(self, s):
        t = parse(s, strict=True)
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t), strict=True)))
        return t

    def test_two_sides_and_aspect_in_prefix_and_postfix_order(self):
        for form in ('RECTANGLE Lib::M', 'Lib::M RECTANGLE', 'NOT RECTANGLE Lib::M', 'Lib::M NOT RECTANGLE'):
            for sep in (' ', '\n'):
                s = 'Check {\nOut = '+form+sep+sep.join(('>= 1 < 5', 'BY', '< 9 >= 2', 'ASPECT', '!= 1', 'MEASURE', 'EXTENTS'))
                s += '\nCOPY Lib::M\n}'
                op = self.tree(s).statements[0].body[0].expression
                self.assertEqual((op.op, [x.name for x in op.operands]),
                                 ("NOT RECTANGLE" if "NOT" in form else "RECTANGLE", ["LIB::M"]))
                by, aspect, measure = op.modifiers
                self.assertEqual([v.source_text for v in op.constraints], [">= 1", "< 5"])
                self.assertEqual((by.kind, [v.source_text for v in by.arguments]), ("BY", ["< 9", ">= 2"]))
                self.assertEqual((aspect.kind, aspect.arguments[0].source_text), ("ASPECT", "!= 1"))
                self.assertEqual((measure.kind, measure.arguments, measure.source_text),
                                 ("MEASURE EXTENTS", [], "MEASURE"+sep+"EXTENTS"))
                self.assertEqual(op.end_offset, measure.end_offset)

    def test_boolean_and_statement_boundaries(self):
        for expr, typ, op in [('A NOT RECTANGLE', ast.DRCOp, 'NOT RECTANGLE'),
                              ('A RECTANGLE', ast.DRCOp, 'RECTANGLE'),
                              ('NOT /* head */ RECTANGLE A', ast.DRCOp, 'NOT RECTANGLE'),
                              ('A NOT RECTANGLE B', ast.BinaryOp, 'NOT'),
                              ('A NOT (RECTANGLE B)', ast.BinaryOp, 'NOT'),
                              ('RECTANGLE (A AND B) MEASURE EXTENTS', ast.DRCOp, 'RECTANGLE'),
                              ('MAGNIFY RECTANGLE A BY 3', ast.DRCOp, 'MAGNIFY'),
                              ('RECTANGLE A OR B', ast.BinaryOp, 'OR')]:
            with self.subTest(expr=expr):
                n = self.tree('Out = '+expr).statements[0].expression
                self.assertIsInstance(n, typ)
                self.assertEqual(n.op, op)
        s = ('R {\nRECTANGLE A > 0 BY > 3 ORTHOGONAL ONLY FIXED CENTERLINE\n'
             'Q NOT INSIDE A\nFIXED::Label = COPY B\nRECTANGLE ENCLOSURE A B ABUT<90 SINGULAR GOOD 1 2 3 4\n}')
        rect, infix, assign, enclosure = self.tree(s).statements[0].body
        self.assertEqual((rect.modifiers[-1].arguments, infix.op, assign.name, enclosure.op),
                         ([], "NOT INSIDE", "FIXED::LABEL", "RECTANGLE ENCLOSURE"))

    def test_validation_and_diagnostic_ranges(self):
        prefix = 'LAYER M 1\nVARIABLE K 2\nOut = '
        fixed = 'RECTANGLE M > 0 BY >= K ORTHOGONAL ONLY FIXED '
        cases = [
            (fixed+'CENTERLINE', None, None), (fixed+'ABUT == 0 CORNER 3', None, None),
            ('RECTANGLE M >= 0 BY == 6 ORTHOGONAL ONLY FIXED CENTERLINE K', None, None),
            ('NOT RECTANGLE M < 4 BY > 8 MEASURE EXTENTS', None, None),
            ('RECTANGLE M <= 2 >= 2', None, None),
            ('RECTANGLE M == (-1)', 'bound', '== (-1)'), ('RECTANGLE M < 0', 'bound', '< 0'),
            ('RECTANGLE M ASPECT > 2 >= 1', 'interval', '>= 1'), ('RECTANGLE M > 2 <= 2', 'interval', '<= 2'),
            ('RECTANGLE M BY == 1', 'side', 'BY == 1'), ('RECTANGLE M MEASURE EXTENTS', 'side', 'MEASURE EXTENTS'),
            ('RECTANGLE M > 0 MEASURE EXTENTS ORTHOGONAL ONLY', 'extents', 'MEASURE EXTENTS'),
            ('RECTANGLE M > 0 ORTHOGONAL ONLY FIXED', 'fixed', 'FIXED'),
            ('RECTANGLE M ASPECT == 1 ASPECT >= 1', 'duplicate', 'ASPECT >= 1'),
            (fixed+'ABUT == 45', 'abut', 'ABUT == 45'), (fixed+'CORNER 0', 'length', '0'),
            (fixed+'CENTERLINE (-2)', 'length', '(-2)'),
            ('RECTANGLE M > 0 BY > 0 ORTHOGONAL ONLY FIXED CENTERLINE', 'centerline_axis', 'CENTERLINE'),
            ('RECTANGLE M == 1 BY >= 2 ORTHOGONAL ONLY FIXED CENTERLINE', 'centerline_axis', 'CENTERLINE'),
            (fixed+'CENTERLINE CORNER 1', 'centerline_conflict', 'CENTERLINE'),
            ('NOT '+fixed+'ABUT == 90', 'output', 'ABUT == 90'),
            ('RECTANGLE M CORNER K', 'output', 'CORNER K'),
        ]
        for row, code, text in cases:
            with self.subTest(row=row):
                src = prefix+row
                self.tree(src)
                ds = validate_svrf(src, strict=True, follow_includes=False).diagnostics
                self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds],
                                 [('semantic.rectangle.'+code, text)] if code else [])
        ds = validate_svrf('Out = NOT RECTANGLE == 1', strict=True, follow_includes=False).diagnostics
        self.assertEqual([d.code for d in ds], ['semantic.drc.missing_operand'])

    def test_source_independent_formatting_and_recovery(self):
        t = self.tree('Out = M NOT RECTANGLE > 1 BY < 5 MEASURE EXTENTS')
        op = t.statements[0].expression
        op.constraints[0].value.value = 2
        op.modifiers[0].arguments[0].value.value = 7
        op.modifiers[-1].kind = 'ORTHOGONAL ONLY'
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t), strict=True)))
        for tail in ('ASPECT', 'BY 3', 'MEASURE', 'ORTHOGONAL', 'CORNER', 'ABUT', 'BY >'):
            src = 'Broken = RECTANGLE M > 1 '+tail+'\nNext { COPY M }'
            with self.subTest(tail=tail):
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                self.assertEqual(parse(src).statements[-1].name, 'NEXT')

    def test_enclosure_dimensions_in_both_orders(self):
        for head in ('ENCLOSE RECTANGLE', 'NOT ENCLOSE RECTANGLE'):
            for form in (head+' A', 'A '+head):
                src = 'LAYER A 1\nVARIABLE D 3\nOut = '+form+' (D + 1) 2 * D ORTHOGONAL ONLY FIXED'
                n = self.tree(src).statements[-1].expression
                layer, width, length = n.operands
                self.assertEqual((n.op,layer.name,width.source_text,length.source_text),
                                 (head,"A","(D + 1)","2 * D"))
                self.assertEqual([m.kind for m in n.modifiers],["ORTHOGONAL ONLY","FIXED"])
                self.assertFalse(validate_svrf(src,strict=True,follow_includes=False).diagnostics)
                bad = src.replace("2 * D", "0").replace("ORTHOGONAL ONLY ", "")
                ds = validate_svrf(bad,strict=True,follow_includes=False).diagnostics
                self.assertEqual({(d.code,bad[d.start_offset:d.end_offset]) for d in ds},
                                 {("semantic.rectangle.dimension","0"),("semantic.rectangle.fixed","FIXED")})
        n = self.tree('Out = (A ENCLOSE RECTANGLE 1 2) NOT ENCLOSE RECTANGLE 3 4').statements[0].expression
        self.assertEqual((n.op,n.operands[0].op),("NOT ENCLOSE RECTANGLE","ENCLOSE RECTANGLE"))

    def test_included_output_length_keeps_its_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            child = Path(tmp) / "checks"
            root.write_text("LAYER Wire 1\nINCLUDE checks\n", encoding="ascii")
            s = "Rule { Wire RECTANGLE > 0 BY > 3 ORTHOGONAL ONLY FIXED CORNER (1 - 1) }"
            child.write_text(s, encoding="ascii")
            ds = validate_svrf_file(root,strict=True,run_directory=Path(tmp)).diagnostics
            d, = ds
            self.assertEqual((d.code, s[d.start_offset:d.end_offset], d.start_offset, d.end_offset, Path(d.filename), d.include_stack),
                             ("semantic.rectangle.length", "(1 - 1)", s.index("("), s.index(")")+1, child, (str(root),)))
