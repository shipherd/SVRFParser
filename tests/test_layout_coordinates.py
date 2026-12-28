"""Coordinate windows, polygon validity and statement boundaries."""

from svrf_parser import ast, parse
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks, check_matrix


HEADS = ("LAYOUT WINDOW", "LAYOUT WINDEL")


class LayoutCoordinatesTests(CrossParserChecks):
    def test_wrapped_signed_fields_and_variables(self):
        for head in HEADS:
            with self.subTest(head=head):
                row = head.replace(" ", "\n") + "\n-8.5 -\n3 // corner\n+2.25\nlimitY"
                src = "VARIABLE limitY 6\n" + row
                tree, _ = self.trees(src)
                self.check(src)
                window = tree.statements[-1]
                self.assertEqual(window.keywords, head.split())
                self.assertEqual(window.source_text, row)
                args = window.arguments
                self.assertEqual([a.source_text for a in args], ["-8.5", "-\n3", "+2.25", "limitY"])
                self.assertEqual([a.value for a in args[:3]], [-8.5, -3, 2.25])
                self.assertIsInstance(args[3], ast.LayerRef)
                contexts = annotate_expression_contexts(tree)
                self.assertEqual([contexts.semantic_context_for(a) for a in args], ["scalar"] * 4)

    def test_same_line_layer_statements(self):
        for head in HEADS:
            window = head + " -3 1 6 9"
            with self.subTest(head=head):
                src = window + " LAYER Stripe 18\nResult = COPY Stripe"
                self.check(src)
                first, layer, _ = self.trees(src)[0].statements
                self.assertEqual(first.source_text, window)
                self.assertIsInstance(layer, ast.LayerDef)
            with self.subTest(head=head, following="derived"):
                self.check("Derived = COPY 18\n" + window + " LAYOUT WINDEL LAYER Derived",
                           "semantic.window_layer.original_layer", "Derived")
            with self.subTest(head=head, following="missing"):
                src = window + " LAYOUT WINDEL LAYER"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                self.check(src, "validation.parse_error")

    def test_following_operations_and_subcommands(self):
        for head in HEADS:
            window = head + " -1 0 3 +7"
            for tail in ("LAYOUT WINDOW CLIP NO", "LAYOUT WINDEL CELL Leaf", "LAYOUT WINDOW LAYER Stripe",
                         "Kept = COPY 8", "Kept { COPY 8 }", "1 AND 2", "AND 1 2"):
                for gap in (" ", "\n"):
                    with self.subTest(head=head, tail=tail, gap=gap):
                        tree, _ = self.trees(window + gap + tail)
                        self.assertEqual([s.source_text for s in tree.statements], [window, tail])

    def test_incomplete_pairs(self):
        cases = []
        for head in HEADS:
            for tail in ("", " -7", " -7 -4", " -7 -4 3"):
                row = head + tail
                cases.append((row, [("semantic.directive.missing_argument", "error", 0, len(row))]))
            row = head + " -7 -4 3 9\n+2"
            cases.append((row + " LAYER Stripe 18", [("semantic.directive.argument_shape", "error", 0, len(row))]))
        check_matrix(self, cases, strict=True)

    def test_bad_field_recovery(self):
        for head in HEADS:
            for bad, site in (("-", "-"), ("+ -3", "+"), ("[ bad = 3 ]", "["), ("bad::", "::")):
                with self.subTest(head=head, bad=bad):
                    src = head + " -5\n2 4 " + bad + "\nKept = COPY 18"
                    self.check(src, "validation.parse_error", site)
                    error, kept = parse(src).statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual(kept.source_text, "Kept = COPY 18")

    def test_numeric_coordinates(self):
        for head in HEADS:
            with self.subTest(head=head):
                self.check(head + " 1 2 Missing 6", "semantic.reference.scalar_undefined", "Missing")
                self.check(head + ' 1 2 "5" 6', "semantic.layout_shape.coordinate", '"5"')
                self.check(head + " 1 2 1e400 6", "semantic.layout_shape.coordinate", "1e400")
                for decl in ("LAYER AxisX 3", 'VARIABLE AxisX "west"', "VARIABLE AxisX 2 3"):
                    self.check(decl + "\n" + head + " AxisX 2 5 6", "semantic.layout_shape.coordinate", "AxisX")

    def test_coordinate_names_require_a_definition(self):
        for head in HEADS:
            with self.subTest(head=head):
                row = head + " 1 2 Bad 6"
                self.check("VARIABLE Bad 5\n" + row)
                self.check(row, "semantic.reference.scalar_undefined", "Bad")

    def test_partially_known_rectangle(self):
        for head in HEADS:
            with self.subTest(head=head):
                row = "VARIABLE EdgeX ENVIRONMENT\n" + head + " EdgeX 2 7 "
                self.check(row + "8")
                self.check(row + "-4", "semantic.directive.polygon_rectangle", "-4")

    def test_rectangle_order_by_axis(self):
        for head in HEADS:
            for tail, site in (("4 1 3 5", "3"), ("1 -2 3 -4", "-4"), ("1 2 1 5", "1"),
                               ("1 2 5 2", "2"), ("1 2 boundX 6", "boundX")):
                with self.subTest(head=head, tail=tail):
                    self.check("VARIABLE boundX -3\n" + head + " " + tail,
                               "semantic.directive.polygon_rectangle", site)

    def test_simple_polygons_and_repeatable_windows(self):
        for head in HEADS:
            with self.subTest(head=head):
                src = head + " -4 1 3 6 5 0 " + head + " 1 1 7 1\n3 3 7 7 1 7 1 1"
                tree, _ = self.trees(src)
                self.assertEqual([len(s.arguments) for s in tree.statements], [6, 12])
                self.check(src)

    def test_invalid_rings(self):
        for head in HEADS:
            for tail in ("-3 1 6 8 0 8 5 1", "-3 1 0 2 3 3", "-3 1 5 1 2 1 2 7",
                         "-3 1 5 1 5 7 2 1 0 7", "-3 1 5 1 5 7 5 1 0 7"):
                with self.subTest(head=head, tail=tail):
                    self.check(head + " " + tail, "semantic.layout_shape.polygon", "-3")
            with self.subTest(head=head, variable=True):
                row = head + " -3 1 AxisX 8 0 8 5 1"
                self.check("VARIABLE AxisX -6\n" + row)
                self.check("VARIABLE AxisX 6\n" + row, "semantic.layout_shape.polygon", "-3")

    def test_clip_remains_a_single_setting(self):
        first = "LAYOUT WINDOW CLIP YES"
        for second in (first, "LAYOUT WINDOW CLIP NO"):
            for gap in (" ", "\n", " LAYOUT WINDOW -3 1 6 9 "):
                with self.subTest(second=second, gap=gap):
                    self.check(first + gap + second, "semantic.directive.duplicate", second)
