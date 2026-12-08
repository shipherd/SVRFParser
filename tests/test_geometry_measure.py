"""Field ownership, scalar/layer roles and recovery for geometric measurements."""
import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class MeasurementTests(unittest.TestCase):
    defs = "LAYER W 2\nLAYER Rim 3\nVARIABLE Tol 3\n"

    def read(self, src):
        p = parse(src, strict=True)
        self.assertTrue(p.structurally_equal(parse(SvrfPrinter().emit(p), strict=True)))
        return p

    def check_codes(self, row, expected):
        src = self.defs + "R {\n" + row + "\n}"
        self.read(src)
        for strict in (False, True):
            issues = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
            self.assertEqual([(d.code, d.severity, src[d.start_offset:d.end_offset]) for d in issues],
                             [(code, "error", site) for code, site in expected])

    def test_angle_permutations_options_and_named_boundaries(self):
        for head, neg in (("ANGLE W >= 120", False), ("W ANGLE >= 120", False), ("ANGLE >= 120 W", False),
                          ("NOT ANGLE W >= 120", True), ("W NOT ANGLE >= 120", True)):
            src = head + "\nOBTUSE\nPATH_CENTERLINE\n ONLY\nTOLERANCE (Tol * 2)\nOBTUSE = COPY W"
            with self.subTest(head=head):
                op, after = self.read(src).statements
                if neg:
                    self.assertEqual(op.op, "NOT")
                    op = op.operand
                self.assertEqual((op.expr.op, op.expr.operand.name, op.constraints[0].op, after.name),
                                 ("ANGLE", "W", ">=", "OBTUSE"))
                self.assertEqual([m.kind for m in op.modifiers], ["OBTUSE", "PATH_CENTERLINE ONLY", "TOLERANCE"])
                self.assertEqual(op.modifiers[-1].arguments[0].op, "*")
                for m in op.modifiers:
                    self.assertEqual(m.source_text, src[m.start_offset:m.end_offset])
        self.check_codes("NOT ANGLE W >= 160 OBTUSE TOLERANCE Tol", [])
        self.assertEqual(self.read("R { ANGLE() > 1 }").statements[0].body[0].expr.name, "ANGLE")

    def test_align_field_ownership_and_boundaries(self):
        for direction in ("HORIZONTAL", "VERTICAL"):
            row = ("DFM ALIGN (W OR Rim) Rim " + direction + " OFFSET_ONLY EXTEND BY Tol "
                   "OUTSIDE BY (3 + 4) INSIDE BY 0 OVERLAP BY .2 MINLENGTH 3 MAXLENGTH 7 "
                   "FILL_IN 4 FILL_OUT 5 FILL_EXT 6 FILL_OVL 7")
            p = self.read("A = " + row + " INSIDE W\nFILL_OUT = COPY W\nINSIDE::R { COPY W }")
            outer, following, rule = p.statements
            n = outer.expression.left
            self.assertEqual((n.op, n.source_text, outer.expression.op, following.name, rule.name),
                             ("DFM ALIGN", row, "INSIDE", "FILL_OUT", "INSIDE::R"))
            primary, reference = n.operands
            self.assertEqual((primary.op, primary.left.name, primary.right.name, reference.name), ("OR", "W", "RIM", "RIM"))
            self.assertEqual(n.constraints, [])
            self.assertEqual([(m.kind, [a.source_text for a in m.arguments]) for m in n.modifiers],
                             [(direction, []), ("OFFSET_ONLY", []), ("EXTEND BY", ["Tol"]), ("OUTSIDE BY", ["(3 + 4)"]),
                              ("INSIDE BY", ["0"]), ("OVERLAP BY", [".2"]), ("MINLENGTH", ["3"]), ("MAXLENGTH", ["7"]),
                              ("FILL_IN", ["4"]), ("FILL_OUT", ["5"]), ("FILL_EXT", ["6"]), ("FILL_OVL", ["7"])])
            self.check_codes(row, [])
        first, after = self.read("DFM\nALIGN { COPY W }").statements
        self.assertEqual((first.op, after.name), ("DFM", "ALIGN"))

    def test_align_zero_depends_on_maxlength(self):
        head = "DFM ALIGN W Rim VERTICAL INSIDE BY 0 EXTEND BY 0 "
        code = "semantic.align.zero_distance"
        for tail, expected in (
                ("OUTSIDE BY 0 FILL_OUT 0", []), ("OUTSIDE BY 2 MAXLENGTH 10", []),
                ("MAXLENGTH 10 OUTSIDE BY Tol FILL_OUT Tol", []),
                ("OUTSIDE BY 0 MAXLENGTH 10 FILL_IN 0 FILL_EXT 0 FILL_OVL 0", [(code, "0")]),
                ("FILL_OUT (-0) MAXLENGTH 10 OUTSIDE BY (2 - 2)", [(code, "(-0)"), (code, "(2 - 2)")])):
            with self.subTest(tail=tail):
                self.check_codes(head+tail, expected)

    def test_align_missing_or_repeated_fields_preserve_next_rule(self):
        start = "DFM ALIGN W Rim "
        fields = "INSIDE BY 1 OUTSIDE BY 2 EXTEND BY 3"
        for bad in ("DFM ALIGN", "DFM ALIGN W", "DFM ALIGN W VERTICAL " + fields, start + fields,
                    start + "W " + fields, start + "VERTICAL EXTEND BY 3 OUTSIDE BY 1",
                    start + "VERTICAL INSIDE BY 1 EXTEND BY 1", start + "HORIZONTAL INSIDE BY 1 OUTSIDE BY 2",
                    start + "VERTICAL INSIDE BY OUTSIDE BY 1 EXTEND BY 2", start + "VERTICAL " + fields + " HORIZONTAL",
                    start + "VERTICAL " + fields + " FILL_EXT", start + "VERTICAL " + fields + ' FILL_IN "bad"',
                    start + "VERTICAL " + fields + " INSIDE BY 4", start + "VERTICAL " + fields + " OFFSET_ONLY OFFSET_ONLY"):
            for gap in (" ", "\n", " /* gap */\r\n"):
                broken = gap.join(bad.split())
                src = broken + "\nAFTER { COPY W }"
                with self.subTest(bad=bad, gap=gap):
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    error, following = parse(src).statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, following.name, following.start_offset),
                                     (broken, "AFTER", len(broken)+1))

    def test_nested_prefix_source_extent(self):
        for prefix in ("DFM COG W > .2", "DFM ALIGN W Rim HORIZONTAL INSIDE BY 1 OUTSIDE BY 2 EXTEND BY 3",
                       "COPY W", "(W OR Rim)", "W::Area"):
            src = "Result = " + prefix + " OR Rim"
            left = self.read(src).statements[0].expression.left
            self.assertEqual((left.source_text, left.start_offset, left.end_offset),
                             (prefix, src.index(prefix), src.index(prefix)+len(prefix)))

    def test_angle_static_ranges(self):
        for row, want in (("ANGLE W >= 90", []), ("(ANGLE W) > 120 OBTUSE", []),
                          ("ANGLE W", [("semantic.angle.constraint","ANGLE W")]),
                          ("ANGLE W > 90", [("semantic.angle.range","90")]),
                          ("NOT ANGLE W > 91", [("semantic.angle.range","91")]),
                          ("ANGLE W == (100 + 80) OBTUSE", [("semantic.angle.range","(100 + 80)")]),
                          ("ANGLE W < (-1) OBTUSE", [("semantic.angle.range","(-1)")]),
                          ("ANGLE W <= Tol TOLERANCE Tol", []),
                          ("ANGLE W > 25 OBTUSE OBTUSE", [("semantic.angle.duplicate","OBTUSE")])):
            with self.subTest(row=row):
                self.check_codes(row, want)

    def test_cog_mode_extent_grid_filename_and_outer_expression(self):
        op = ("DFM COG W ELLIPSEDEN >= .45\nEDGE COUNT 16\nINSIDE OF LAYER Rim BY POLYGON\n"
              "WINDOW 12 18 STEP 3 6 BACKUP\nCENTERS 2 ERROR ONLY\nRDB \"MiXeD Out.rdb\"")
        src = self.defs + "R {\n" + op + "\nCOPY W\n}\nRDB = COPY Rim"
        r, after = self.read(src).statements[-2:]
        n, nxt = r.body
        self.assertEqual((after.name, nxt.op, [a.name for a in n.operands]), ("RDB", "COPY", ["W"]))
        self.assertEqual((n.constraints[0].kind, n.constraints[0].arguments[0].op), ("ELLIPSEDEN", ">="))
        self.assertEqual([m.kind for m in n.modifiers], ["EDGE COUNT", "INSIDE OF LAYER", "WINDOW", "STEP",
                                                        "BACKUP", "CENTERS", "ERROR ONLY", "RDB"])
        layers = n.modifiers[1].arguments
        self.assertEqual((layers[0].name, layers[1].text), ("RIM", "BY POLYGON"))
        self.assertEqual([a.value for a in n.modifiers[3].values], [3,6])
        dest, = n.modifiers[-1].arguments
        self.assertEqual((dest.value, src[dest.start_offset:dest.end_offset]), ("MiXeD Out.rdb", '"MiXeD Out.rdb"'))
        self.check_codes(op, [])
        for suffix in ("INSIDE OF (-1) (-2) 10 11", "INSIDE OF EXTENT", "RECTDEN > .5 CENTERS MAX", 'RDB "missing"'):
            row = "DFM COG W " + ("" if suffix.startswith("RECTDEN") else "> 1 ") + suffix
            self.check_codes(row, [])
        outer = self.read("A = DFM COG W > 1 WINDOW 3 AND Rim").statements[0].expression
        self.assertEqual((outer.op, outer.left.op, outer.right.name), ("AND", "DFM COG", "RIM"))
        for name in ("RDB","INSIDE","WINDOW"):
            n, next_rule = self.read("DFM COG W > 0\n"+name+" { COPY W }").statements
            self.assertEqual((n.modifiers, next_rule.name), ([], name))

    def test_cog_semantic_fields(self):
        for tail, want in (("ELLIPSEDEN > .4 EDGE COUNT 14", [("semantic.cog.edges","14")]),
                           ("RECTDEN >= .2 EDGE COUNT 4", [("semantic.cog.ellipse","EDGE COUNT 4")]),
                           ("> 2 STEP 2", [("semantic.cog.window","STEP 2")]),
                           ("> 2 BACKUP", [("semantic.cog.window","BACKUP")]),
                           ("> 2 WINDOW 12 16 STEP 4 6", [("semantic.cog.step","6")]),
                           ("> 2 WINDOW 8 (-1)", [("semantic.cog.dimension","(-1)")]),
                           ("> 2 WINDOW 8 4 CENTERS 4", [("semantic.cog.center","4")]),
                           ("> 2 WINDOW 3 CENTERS MAX CENTERS 1", [("semantic.cog.duplicate","CENTERS 1")])):
            with self.subTest(tail=tail):
                self.check_codes("DFM COG W " + tail, want)

    def test_line_breaks_inside_heads_and_fields(self):
        for row in ('DFM COG W ELLIPSEDEN > .5 EDGE COUNT 16 INSIDE OF LAYER Rim BY POLYGON '
                    'WINDOW 8 8 STEP 2 2 BACKUP CENTERS 1 ERROR ONLY RDB "case.rdb"',
                    'NOT ANGLE W > 120 OBTUSE PATH_CENTERLINE ONLY TOLERANCE 2',
                    'DFM ALIGN W Rim VERTICAL OFFSET_ONLY INSIDE BY 1 OUTSIDE BY 2 EXTEND BY 3 OVERLAP BY .5 '
                    'MINLENGTH 1 MAXLENGTH 9 FILL_IN 4 FILL_OUT 5 FILL_EXT 6 FILL_OVL 7'):
            words = row.split()
            layouts = ["\n".join(words), " /* gap */\n".join(words)]
            layouts.extend(" ".join(words[:i]) + "\n" + " ".join(words[i:]) for i in range(1, len(words)))
            def body(text):
                return self.read("R {\n" + text + "\nCOPY W\n}").statements[0].body
            original, after = body(row)
            for layout in layouts:
                with self.subTest(layout=layout):
                    actual, following = body(layout)
                    self.assertTrue(actual.structurally_equal(original))
                    self.assertTrue(following.structurally_equal(after))

    def test_cog_head_does_not_consume_a_new_definition(self):
        for decl, node_type, name in (("COG = COPY W", ast.LayerAssignment, "COG"),
                                      ("COG { COPY W }", ast.RuleCheckBlock, "COG"),
                                      ("COG::check { COPY W }", ast.RuleCheckBlock, "COG::CHECK")):
            with self.subTest(decl=decl):
                head, next_node = self.read("DFM\n" + decl).statements
                self.assertEqual(head.op, "DFM")
                self.assertIsInstance(next_node, node_type)
                self.assertEqual(next_node.name, name)

    def test_malformed_fields_stop_before_next_rule(self):
        for bad in ("ANGLE W > 30 TOLERANCE", "ANGLE W > 30 PATH_CENTERLINE", "DFM COG W", "DFM COG W ELLIPSEDEN",
                    "DFM COG W > 2 WINDOW", "DFM COG W > 2\nRDB", "DFM COG W > 2 INSIDE OF 1 3",
                    "DFM COG W > 2 INSIDE OF -1 3 4 5", "DFM COG W > 2 ERROR", "DFM COG W > 2 CENTERS"):
            src = bad + "\nAFTER { COPY W }"
            with self.subTest(bad=bad):
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                err, after = parse(src).statements
                self.assertEqual((type(err), after.name), (ast.ErrorNode, "AFTER"))
