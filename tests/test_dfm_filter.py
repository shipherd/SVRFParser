import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class DfmFilterTests(CrossParserChecks):
    def operation(self, text):
        tree, _ = self.trees("Result = " + text + "\nKeep = Tracks")
        result, following = tree.statements
        op = result.expression
        self.assertEqual((op.source_text, op.constraints, following.name), (text, [], "KEEP"))
        self.assertEqual(len(op.operands), 1)
        self.assertTrue(all(isinstance(m, ast.GeometryOption) for m in op.modifiers))
        return op

    def test_criteria_own_their_bounds_and_skew(self):
        op = self.operation(
            "dfm filter Tracks shapearea > (areaLimit + 2) <= 7 SHAPEPERIM < 20\n"
            "EDGELENGTH != 3 SIZEX >= 4 SIZEY <= 5 ORIENTATION vertical\n"
            "EDGECOUNT == 6 ANGLEDCOUNT >= 1 < 4 skew\nonly HOLECOUNT == 0 POLYGONS MULTIGONS")
        self.assertEqual((op.op, op.operands[0].name), ("DFM FILTER", "TRACKS"))
        self.assertEqual([m.kind for m in op.modifiers], [
            "SHAPEAREA", "SHAPEPERIM", "EDGELENGTH", "SIZEX", "SIZEY", "ORIENTATION",
            "EDGECOUNT", "ANGLEDCOUNT", "HOLECOUNT", "POLYGONS", "MULTIGONS"])
        low, high = op.modifiers[0].arguments
        self.assertEqual((low.source_text, low.value.op, high.value.value), ("> (areaLimit + 2)", "+", 7))
        self.assertEqual(op.modifiers[5].arguments[0].kind, "VERTICAL")
        angled = op.modifiers[7]
        self.assertEqual(angled.source_text, "ANGLEDCOUNT >= 1 < 4 skew\nonly")
        self.assertEqual([a.source_text for a in angled.arguments], [">= 1", "< 4", "skew\nonly"])
        self.assertEqual(angled.arguments[-1].kind, "SKEW ONLY")
        for flag in ("POLYGONS", "MULTIGONS"):
            self.assertEqual(self.operation("DFM FILTER Tracks " + flag).modifiers[0].arguments, [])

    def test_inverted_filter_survives_formatting(self):
        for src in ("(TRACKS)", "(TRACKS OR ISLANDS)", '("mixedName")'):
            with self.subTest(layer=src):
                op = self.operation("DFM FILTER " + src + " ORIENTATION SQUARE")
                layer, = op.operands
                self.assertEqual(layer.source_text, src)
                self.assertEqual(SvrfPrinter().emit(op), "DFM FILTER " + src + " ORIENTATION SQUARE")
        positive = self.operation("DFM FILTER Tracks POLYGONS")
        negative = self.operation("DFM FILTER (Tracks) POLYGONS")
        self.assertFalse(positive.structurally_equal(negative))

    def test_cellboundary_modes_and_scalar_fields(self):
        bare = self.operation("DFM CELLBOUNDARY Tracks")
        self.assertEqual((bare.op, bare.modifiers), ("DFM CELLBOUNDARY", []))
        self.assertEqual(self.operation("DFM CELLBOUNDARY Tracks USER").modifiers[0].kind, "USER")
        op = self.operation("DFM CELLBOUNDARY (Tracks OR Islands) ALL DEPTH levels\nMINAREA (2 * stepSize)")
        mode, depth, area = op.modifiers
        self.assertEqual((mode.kind, depth.arguments[0].name, area.arguments[0].op), ("ALL", "LEVELS", "*"))
        self.assertEqual([f.source_text for f in op.modifiers], ["ALL", "DEPTH levels", "MINAREA (2 * stepSize)"])

    def test_wrapped_fields_and_statement_boundaries(self):
        for sep in (" ", "\n", "\r\n// join\r\n"):
            with self.subTest(sep=sep):
                text = sep.join("DFM FILTER Tracks ORIENTATION HORIZONTAL ANGLEDCOUNT <= 4 SKEW ALSO".split())
                op = self.operation(text)
                self.assertEqual(op.modifiers[-1].arguments[-1].kind, "SKEW ALSO")
        for expr, key in (("DFM FILTER Tracks SIZEX > 1", "SIZEY"), ("DFM CELLBOUNDARY Tracks", "DEPTH")):
            with self.subTest(expr=expr):
                tree, _ = self.trees("R { " + expr + "\n" + key + " = Tracks\n" + expr +
                                     "\n" + key + " OR Tracks\n" + expr + " OR Tracks }")
                one, assign, two, separate, joined = tree.statements[0].body
                self.assertEqual((one.source_text, assign.name, two.source_text), (expr, key, expr))
                self.assertEqual((separate.left.name, joined.left.source_text), (key, expr))

    def test_invalid_fields_preserve_following_assignment(self):
        forms = {
            "FILTER": ("", "Tracks", "POLYGONS", "Tracks SHAPEAREA", "Tracks EDGECOUNT ==",
                       "Tracks SIZEX\nSIZEY > 4", "Tracks HOLECOUNT >=\nPOLYGONS",
                       "Tracks SIZEX >= 1 < 2 <= 3", "Tracks SIZEY > (1", "(Tracks HOLECOUNT < 2",
                       "Tracks ORIENTATION", "Tracks ORIENTATION\nDIAGONAL", "Tracks POLYGONS > 2",
                       "Tracks ANGLEDCOUNT == 2 SKEW", "Tracks EDGECOUNT != 0 SKEW ALSO",
                       "Tracks POLYGONS POLYGONS", "Tracks SHAPEPERIM > 1\nSHAPEPERIM <= 2"),
            "CELLBOUNDARY": ("", "ALL", "Tracks USER ALL", "Tracks DEPTH", "Tracks DEPTH\nMINAREA 2",
                             "Tracks DEPTH 1 DEPTH 2", 'Tracks MINAREA "x"', "Tracks MINAREA 2 3",
                             "Tracks USER [stray = 4]"),
        }
        for op, tails in forms.items():
            for tail in tails:
                with self.subTest(op=op, tail=tail):
                    src = "Broken = DFM " + op + " " + tail + "\nKeep = Tracks"
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    tree, errors = parse_with_diagnostics(src)
                    self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                    broken, following = tree.statements
                    self.assertIsInstance(broken, ast.ErrorNode)
                    self.assertEqual(following.name, "KEEP")
                    if os.getenv("SVRF_NATIVE_EXE"):
                        self.native(src, "--strict", "--ast", rc=1)
