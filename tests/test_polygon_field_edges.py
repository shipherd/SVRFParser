"""POLYGON fields and adjacent layout objects."""

from svrf_parser import ast, parse
from tests.parser_checks import CrossParserChecks


class PolygonFieldEdges(CrossParserChecks):
    def test_layer_before_operation(self):
        for tail in ("AND 1 2", "NOT INSIDE 1 2", "AND 1 > 2", "1 AND 2", "1 AND > 2",
                     "1 SIZE BY 2", '1 WITH TEXT "p"', '(1 OR 2) WITH TEXT "p"'):
            with self.subTest(tail=tail):
                row = "POLYGON -3 -2 4 5 7"
                src = row + " " + tail
                tree, _ = self.trees(src)
                self.assertEqual([s.source_text for s in tree.statements], [row, tail])
                self.check(src)

    def test_wrapped_contour_and_text(self):
        rows = ["VARIABLE Left -3", 'LAYER "TEXT" 7', 'POLYGON Left -2 4 -2\n4 5 Left 5 "TEXT"',
                'TEXT "POLYGON" 0 1 "TEXT"', 'POLYGON -3 -2 4 5 "TEXT"', "TEXT 0 1"]
        src = "\n".join(rows)
        tree, _ = self.trees(src)
        self.assertEqual([s.source_text for s in tree.statements], rows)
        self.check(src)
        self.check("POLYGON Left -2 4 5 7", "semantic.reference.scalar_undefined", "Left")
        self.check("POLYGON -3 -2 4 5 Right", "semantic.reference.undefined", "Right")

    def test_text_does_not_consume_polygon(self):
        row = "POLYGON -3 -2 4 5 7"
        for head in ("TEXT", "LAYOUT TEXT"):
            with self.subTest(head=head):
                src = head + "\n" + row
                self.check(src, "validation.parse_error", "POLYGON")
                error, kept = parse(src).statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual(kept.source_text, row)

    def test_rejected_fields_keep_next_statement(self):
        for field, site in (("(0 0) (3 4)", "("), ("(inner = 1) 0 3 4", "("), ("0 0 ... 3 4", ".")):
            with self.subTest(field=field):
                src = "POLYGON " + field + " 7\nTEXT 0 1"
                pos = src.index(site)
                self.check_diagnostics(src, [("validation.parse_error", "error", pos, pos+1)])
                error, kept = parse(src).statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual(kept.source_text, "TEXT 0 1")
