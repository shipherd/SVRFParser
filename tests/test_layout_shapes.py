"""Located layout objects, numeric variables and provable polygon errors."""
import json
import os
from itertools import permutations

from svrf_parser import ast, parse
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks, check_matrix


class LayoutShapeTests(CrossParserChecks):
    def test_roles_and_locations(self):
        src = ('LAYER Wire 10\nLAYER SetA Wire 11\nVARIABLE dx 5\n'
               'LAYOUT POLYGON 2 -2.5 0\ndx 4 SetA 7 Top*\n'
               'LAYOUT TEXT "Pad B" dx -1 Wire 0 "Cell Name"\n'
               'TEXT Sig-A 0 1 SetA\nTEXT dx -2')
        tree, _ = self.trees(src)
        self.check(src)
        annotations = annotate_expression_contexts(tree)
        for stmt, roles, fields in zip(tree.statements[3:], (
                "literal scalar scalar scalar scalar layer literal literal",
                "literal scalar scalar layer literal literal",
                "literal scalar scalar layer", "scalar scalar"), (
                ["2", "-2.5", "0", "dx", "4", "SetA", "7", "Top*"],
                ['"Pad B"', "dx", "-1", "Wire", "0", '"Cell Name"'],
                ["Sig-A", "0", "1", "SetA"], ["dx", "-2"]), strict=True):
            self.assertEqual([x.source_text for x in stmt.arguments], fields)
            self.assertEqual([annotations.semantic_context_for(x) for x in stmt.arguments], roles.split())
        self.assertIsInstance(tree.statements[3].arguments[-1], ast.TraceName)
        self.assertEqual(tree.statements[3].arguments[-1].name, "Top*")
        self.assertEqual(tree.statements[5].arguments[0].name, "Sig-A")

    def test_rectangle_and_scalar_errors(self):
        for head in ("POLYGON", "LAYOUT POLYGON 2"):
            with self.subTest(head=head):
                self.check(f"VARIABLE low 4\n{head} low 1 3 5 2", "semantic.directive.polygon_rectangle", "3")
                self.check(f"{head} -5 -3 1 -4 2", "semantic.directive.polygon_rectangle", "-4")
                self.check(f"{head} -5 -3 1 -2 2")
                self.check(f"{head} 0 missing 4 5 3", "semantic.reference.scalar_undefined", "missing")
                self.check(f'LAYER L 7\n{head} L 0 4 5 3', "semantic.layout_shape.coordinate", "L")
                self.check(f'VARIABLE X "bad"\n{head} X 0 4 5 3', "semantic.layout_shape.coordinate", "X")
        for source in ("POLYGON 0 1 2", "POLYGON 1 2 3 4 5 6"):
            self.check(source, "semantic.directive.polygon_coordinates", source)

    def test_all_square_orders(self):
        # A tour through a square's four corners is simple iff it follows the perimeter.
        points = ("0 0", "2 0", "2 2", "0 2")
        cases = []
        for order in permutations(range(4)):
            simple = all((order[i] - order[i-1]) % 2 for i in range(4))
            coords = " ".join(points[i] for i in order)
            for head in ("POLYGON ", "LAYOUT POLYGON 4 "):
                error = ("semantic.layout_shape.polygon", "error", len(head), len(head)+1)
                cases.append((head + coords + " 9", [] if simple else [error]))
        check_matrix(self, cases, strict=True)

    def test_rings_and_layers(self):
        self.check("POLYGON 0 0 4 0 2 2 4 4 0 4 0 0 1")
        for coords in ("1 1 2 2 3 3", "1 1 2 2 2 2", "1 1 5 1 3 1 3 3"):
            self.check_diagnostics("POLYGON " + coords + " 9", [("semantic.layout_shape.polygon", "error", 8, 9)])
        for row in ("POLYGON 0 0 1 1", "LAYOUT POLYGON 2 0 0 1 1", "TEXT Pin 1 2", "LAYOUT TEXT Pin 1 2"):
            with self.subTest(row=row):
                self.check("Derived = COPY 2\n" + row + " Derived", "semantic.layout_shape.original_layer", "Derived")
                self.check(row + " 1048576", "semantic.layout_shape.layer_number", "1048576")
                self.check(row + " 1.5", "semantic.layout_shape.layer_number", "1.5")
                self.check(row + " Missing", "semantic.reference.undefined", "Missing")

    def test_label_type_and_cell(self):
        for row in ('TEXT 0 -2', 'TEXT 007 1 2 10', 'TEXT label -1 2 3', 'LAYOUT TEXT "Pin A" 0 0 1 "A*B"',
                    'LAYOUT TEXT Sig-1 1 -2 10 7', 'LAYOUT TEXT "Copy" 0 0 1 3 Cell::Typ'):
            with self.subTest(row=row):
                self.trees(row)
                self.check(row)
        self.check('TEXT "" 0 1 3', "semantic.layout_shape.label", '""')
        self.check('LAYOUT TEXT Pin 0 1 3 -1', "semantic.layout_shape.type", "-1")
        self.check('LAYOUT POLYGON 2 0 0 1 1 3 4.5', "semantic.layout_shape.type", "4.5")
        self.check('LAYOUT TEXT Pin 0 1 3 4 ""', "semantic.layout_shape.cell", '""')
        for n in (16383, 16384):
            label = '"' + "x"*n + '"'
            self.check("LAYOUT TEXT " + label + " 0 1 3", "semantic.layout_shape.label" if n>16383 else None, label)

    def test_boundaries_and_recovery(self):
        for row in ("TEXT 1 2", "TEXT Z 1 2 3", "LAYOUT POLYGON 2 0 0 1 1 3", "POLYGON 0 0 1 1 4"):
            for tail in ("1 AND 2", "Next = COPY 1", "Next { COPY 1 }", "TEXT DEPTH ALL",
                         "LABEL ORDER 1 2", "LAYOUT TEXT FILE names"):
                with self.subTest(row=row, tail=tail):
                    tree, _ = self.trees(row + "\n" + tail)
                    self.assertEqual([x.source_text for x in tree.statements], [row, tail])
        for row, site in (("LAYOUT POLYGON 1 0 0 2", "1"), ("LAYOUT POLYGON 2.0 0 0 1 1 2", "2.0"),
                          ("LAYOUT POLYGON 3 0 0 1 1 2", "Keep"), ("LAYOUT POLYGON 2 0 0 1 1 2 3 4", "4"),
                          ("TEXT Pin 2 3", "Keep"), ("LAYOUT TEXT Pin 2", "Keep")):
            with self.subTest(row=row):
                src = row + "\nKeep = COPY 8"
                self.check(src, "validation.parse_error", site)
                tree = parse(src)
                self.assertEqual(tree.statements[-1].source_text, "Keep = COPY 8")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
