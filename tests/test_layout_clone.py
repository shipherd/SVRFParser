"""Layout cloning fields, reference roles, geometry and statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


LAYER = "LAYOUT CLONE BY LAYER"
POLYGON = "LAYOUT CLONE BY POLYGON"
PREFIX = "semantic.layout_clone."
SYNTAX = "validation.parse_error"


class LayoutCloneTests(CrossParserChecks):
    def test_located_fields(self):
        cases = (
            (LAYER, ["TrackA", '"Marker B"', 'Layer::"Side C"', "Slice:7", "+11"],
             ["TRACKA", "Marker B", "LAYER::Side C", "SLICE:7", 11]),
            (POLYGON, ["-2.75", "-.6", "xEdge", "+8.25e1", "0"], [-2.75, -.6, "XEDGE", 82.5, 0]),
        )
        for title, raw, expected in cases:
            for gap in (" ", " // wrap\r\n "):
                with self.subTest(title=title, gap=gap):
                    head = gap.join(title.lower().split())
                    body = gap.join([head, *raw])
                    src = "  " + body + " // end"
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                    pos = 2 + len(head)
                    for field, spelling, value in zip(node.arguments, raw, expected, strict=True):
                        pos += len(gap)
                        self.assertEqual((field.start_offset, field.end_offset), (pos, pos + len(spelling)))
                        self.assertEqual(field.source_text, spelling)
                        pos += len(spelling)
                        if not isinstance(value, str):
                            self.assertIsInstance(field, ast.NumberLiteral)
                            self.assertEqual(field.value, value)
                        elif spelling.startswith('"'):
                            self.assertIsInstance(field, ast.StringLiteral)
                            self.assertEqual(field.value, value)
                        else:
                            self.assertIsInstance(field, ast.LayerRef)
                            self.assertEqual(field.name, value)
                            self.assertIn(spelling, SvrfPrinter().emit(tree))

    def test_original_layers(self):
        src = ('LAYER Foil 19\nLAYER "Mixed Film" 26\n' + LAYER + ' Foil "Mixed Film" 0 1048575\n'
               + LAYER + " Foil 19")
        self.trees(src)
        self.check(src)
        for number in ("-2", "3.25", "1048576"):
            self.check(LAYER + " 7 " + number, PREFIX+"layer_number", number)
        self.check(LAYER + ' ""', PREFIX+"layer_name", '""')
        self.check(LAYER + " MissingFilm", "semantic.reference.undefined", "MissingFilm")
        setup = "LAYER Foil 19\nShaped = COPY Foil\n"
        for layer in ("Shaped", '"Shaped"'):
            self.check(setup + LAYER + " Foil " + layer, PREFIX+"original_layer", layer)

    def test_polygon_winding_closure_and_shared_sets(self):
        rows = [POLYGON + " " + tail for tail in (
            "-4.25 -3.5 +.75 12 0", "1 1 7 1 4 9 0", "1 1 4 9 7 1 1 1 0",
            "-6 3 -1 5 2 9 -6 10 1048576",
        )]
        src = "\n".join(rows)
        tree, _ = self.trees(src)
        self.assertEqual([n.source_text for n in tree.statements], rows)
        self.check(src)

    def test_scalar_references_and_rectangle_order(self):
        setup = "VARIABLE xEdge 2.5\nVARIABLE yEdge -1\n"
        src = setup + POLYGON + " -3 -2 xEdge yEdge 4"
        self.trees(src)
        self.check(src)
        for tail, site in (("3 -2 xEdge yEdge 4", "xEdge"), ("0 -1 xEdge yEdge 4", "yEdge"),
                           ("0 2 0 2 9", "0"), ("2 4 7 3 1", "3")):
            self.check(setup + POLYGON + " " + tail, PREFIX+"rectangle", site)
        self.check(POLYGON + " 1 2 xMissing 7 0", "semantic.reference.scalar_undefined", "xMissing")
        for decl in ('VARIABLE yPos "Wire"', "VARIABLE yPos 1 2", "LAYER yPos 12"):
            self.check(decl + "\n" + POLYGON + " 0 0 2 yPos 1", PREFIX+"coordinate", "yPos")
        for literal in ("-1", "3.625"):
            self.check(POLYGON + " -3 0 5 2 " + literal, PREFIX+"set", literal)
        self.check(setup + POLYGON + " 0 0 2 3 xEdge", SYNTAX, "xEdge")

    def test_non_simple_and_degenerate_polygons(self):
        for tail in ("-3 2 4 8 -3 8 4 2 1", "-3 2 1 2 5 2 9", "-3 3 4 7 -3 3 8",
                     "-3 2 3 2 2 2 1 5 4", "-3 2 1 2 4 5 1 2 4 9 5"):
            with self.subTest(tail=tail):
                src = POLYGON + " " + tail
                self.trees(src)
                pos = len(POLYGON) + 1
                self.check_diagnostics(src, [(PREFIX+"polygon", "error", pos, pos+2)])

    def test_invalid_fields(self):
        for head, tail, site in (
            (LAYER, "", ""), (LAYER, ' "Broken', '"Broken'), (LAYER, " Film::", "::"),
            (LAYER, " 5,7", ","), (LAYER, " 3 [ local = 1 ]", "["),
            (POLYGON, "", ""), (POLYGON, " 1 2 3", ""), (POLYGON, " 0 0 3 5", ""),
            (POLYGON, " 0 0 3 5 2 4", ""), (POLYGON, ' 0 "a" 2 3 4', '"a"'),
            (POLYGON, " 0 0 1 +", "+"), (POLYGON, " 0 0 2 3 (4)", "("),
            (POLYGON, " 0 0 2 3 1\n,", ","), (POLYGON, " 0 0 1 2 3 * 5", "*"),
        ):
            with self.subTest(head=head, tail=tail):
                self.check(head + tail, SYNTAX, site)

    def test_full_heads_only(self):
        for head in (LAYER, POLYGON):
            for suffix in ("X", "::Tag = COPY 1", ":Tag = COPY 1", " = COPY 1", " { COPY 1 }"):
                tokens = list(Lexer(head + suffix).tokens())
                self.assertIsNone(match_tokens(tokens, 0))
        for placement in ("ROTATED", "TRANSFORMED"):
            src = "LAYOUT CLONE " + placement + " PLACEMENTS YES"
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertEqual(node.keywords + node.arguments, src.split())

    def test_adjacent_statements_and_paths(self):
        for body in (LAYER + " Foil 6", POLYGON + " -1 -3 2 6 4"):
            for following in ("LAYER NextA 8", "RuleA { COPY Foil }", "Polygon::A = COPY 1",
                              "1 AND Foil", "Foil AND Film", "LAYOUT PATH ./Mixed/Top-A.gds",
                              LAYER + " Film", POLYGON + " 0 0 3 7 8"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        tree, _ = self.trees(body + gap + following)
                        left, right = tree.statements
                        self.assertEqual((left.source_text, right.source_text), (body, following))
                        if following.startswith("LAYOUT PATH"):
                            self.assertIn("./Mixed/Top-A.gds", SvrfPrinter().emit(tree))

    def test_recovery_stops_before_next_statement(self):
        for body in (LAYER, LAYER + " Foil,Film", POLYGON + " 0 2 4 5", POLYGON + " 1 [ local = 7 ]",
                     POLYGON + " 0 0 2 3 badSet", POLYGON + " 2 3 4 +"):
            for following in ("Kept = COPY Foil", "1 AND Film", "LAYER Film 7", "RuleA { COPY Foil }"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, gap=gap, following=following):
                        self.assert_recovery(body, gap, following)
        self.assert_recovery(LAYER + " Foil::", "\n", "Kept = COPY Foil")

    def assert_recovery(self, body, gap, following):
        src = body + gap + following
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            left, right = root["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(body + gap), len(src))))
