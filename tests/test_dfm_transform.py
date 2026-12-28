from itertools import product
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


OP = "DFM TRANSFORM"
DEFS = "LAYER Ribbon 3\nLAYER Islands 6\nVARIABLE Theta 15\nVARIABLE Delta 0.5\n"


class TransformTests(CrossParserChecks):
    def operation(self, tail):
        src = DEFS + "Moved = " + OP + " " + tail + "\nKept = Ribbon"
        tree, _ = self.trees(src)
        self.check(src)
        moved, kept = tree.statements[-2:]
        op = moved.expression
        self.assertIsInstance(op, ast.DRCOp)
        self.assertEqual((op.op, op.source_text, op.constraints, kept.name), (OP, OP + " " + tail, [], "KEPT"))
        self.assertEqual(len(op.operands), 1)
        self.assertTrue(all(isinstance(m, ast.GeometryOption) for m in op.modifiers))
        return op

    def test_optional_fields_and_origins(self):
        self.assertEqual(self.operation("Ribbon").modifiers, [])
        for tail in ("", " CENTROID", " CLUSTER (Islands OR Ribbon)"):
            with self.subTest(tail=tail):
                angle, origin = self.operation("Ribbon ROTATION Theta INPLACE" + tail).modifiers
                self.assertEqual((angle.arguments[0].name, origin.kind, origin.source_text),
                                 ("THETA", "INPLACE", "INPLACE" + tail))
                if not tail:
                    self.assertEqual(origin.arguments, [])
                else:
                    mode, = origin.arguments
                    self.assertEqual((mode.kind, mode.source_text), (tail.split()[0], tail.strip()))
                    self.assertEqual([expr.op for expr in mode.arguments], ["OR"] if mode.kind == "CLUSTER" else [])

    def test_signed_center_and_reflections(self):
        op = self.operation("(Ribbon OR Islands) ROTATION -37.5 CENTER (Delta*2) -3 FLIPX (Theta-1) FLIPY 0")
        self.assertEqual(op.operands[0].op, "OR")
        rotation, flip_x, flip_y = op.modifiers
        self.assertEqual([m.kind for m in op.modifiers], ["ROTATION", "FLIPX", "FLIPY"])
        self.assertEqual(rotation.source_text, "ROTATION -37.5 CENTER (Delta*2) -3")
        angle, center = rotation.arguments
        x, y = center.arguments
        self.assertEqual((angle.value, center.kind, center.source_text), (-37.5, "CENTER", "CENTER (Delta*2) -3"))
        self.assertEqual((x.op, x.left.name, y.value, y.source_text), ("*", "DELTA", -3, "-3"))
        self.assertEqual((flip_x.arguments[0].op, flip_y.arguments[0].value), ("-", 0))
        pair = self.operation("Ribbon ROTATION 0 CENTER Delta+1 4").modifiers[0].arguments[1]
        self.assertEqual([v.source_text for v in pair.arguments], ["Delta+1", "4"])
        flip, = self.operation("Ribbon FLIPY -Delta").modifiers
        self.assertEqual((flip.kind, flip.arguments[0].op), ("FLIPY", "-"))

    def test_property_and_cluster_spans(self):
        words = ("DFM", "traNsFoRm", "Ribbon", "rotation", '"Axis Key"', "FlipX", "0", "FLIPY",
                 "Delta", "InPlace", "CluSter", "Islands")
        for sep in (" ", "\n", "\r\n // boundary\r\n "):
            with self.subTest(separator=sep):
                text = sep.join(words)
                src = DEFS + "R {\nMoved = " + text + "\nFLIPX = Ribbon\nRibbon OR FLIPX\n}"
                root, _ = self.trees(src)
                moved, following, union = root.statements[-1].body
                op = moved.expression
                self.assertEqual((op.source_text, following.name, union.op), (text, "FLIPX", "OR"))
                self.assertEqual(op.operands[0].name, "RIBBON")
                rotation, _, _, origin = op.modifiers
                prop, = rotation.arguments
                self.assertIsInstance(prop, ast.DfmPropertyLabel)
                self.assertEqual((prop.name, prop.source_text), ("Axis Key", '"Axis Key"'))
                self.assertEqual(rotation.source_text, sep.join(words[3:5]))
                cluster, = origin.arguments
                layer, = cluster.arguments
                self.assertIsInstance(layer, ast.LayerRef)
                self.assertEqual((origin.source_text, cluster.kind, cluster.source_text, layer.name),
                                 (sep.join(words[-3:]), "CLUSTER", sep.join(words[-2:]), "ISLANDS"))
                self.assertEqual(SvrfPrinter().emit(op),
                                 'DFM TRANSFORM RIBBON ROTATION "Axis Key" FLIPX 0 FLIPY DELTA INPLACE CLUSTER ISLANDS')

    def test_infix_boundaries(self):
        suffixes = (" OR Islands", "\nIslands OR Ribbon", "\nFLIPY OR Islands")
        for center, suffix in product(("", " CENTER 1 -2"), suffixes):
            with self.subTest(center=center, suffix=suffix):
                text = OP + " Ribbon ROTATION 30" + center
                root, _ = self.trees("R { " + text + suffix + " }")
                body = root.statements[0].body
                self.assertEqual((len(body), body[-1].op), (1 + int(suffix.startswith("\n")), "OR"))
                op = body[0] if len(body) == 2 else body[0].left
                self.assertEqual(op.source_text, text)

    def test_missing_values_preserve_infix_line(self):
        for tail in ("", "Ribbon ROTATION", "Ribbon FLIPX", "Ribbon ROTATION 5 CENTER 0", "Ribbon INPLACE CLUSTER"):
            with self.subTest(tail=tail):
                src = "R {\nBroken = " + OP + " " + tail + "\nIslands OR Ribbon\n}"
                tree, diagnostics = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in diagnostics], ["parser.parse_error"])
                broken, following = tree.statements[0].body
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.op, "OR")

    def test_strict_errors_preserve_definition(self):
        tails = ("", "FLIPX 1", "ROTATION 10", "Ribbon Islands", *("Ribbon " + t for t in (
            "ROTATION", "ROTATION CENTER 1 2", 'ROTATION "" INPLACE', 'ROTATION "turn"', "ROTATION 1 + INPLACE",
            'ROTATION "turn" FLIPY 1', 'ROTATION "turn" CENTER 0 1 INPLACE', 'ROTATION "turn"\nCENTER 2 3\nINPLACE',
            "ROTATION 5 CENTER 0 1 INPLACE\nCENTROID", "ROTATION 5 CENTER 0", "ROTATION 5 CENTER 0 1 2",
            "ROTATION 5 CENTER 0 FLIPY 1", "CENTER 1 2", 'ROTATION 5 CENTER "x" 1', "ROTATION (Theta + 2",
            "FLIPX", "FLIPY", 'FLIPX "name"', 'FLIPX - "name"', "FLIPX FLIPY 0", "FLIPX - FLIPY", "INPLACE + 2",
            "CLUSTER Islands", "CENTROID", "INPLACE CLUSTER", "FLIPY\n[\nx = 1\n]",
            "INPLACE CLUSTER CENTROID", "INPLACE CENTROID CLUSTER Islands", "INPLACE CLUSTER Islands CENTROID",
            "INPLACE CENTROID CENTROID", "ROTATION 3 ROTATION 4", "FLIPX 1 FLIPX 2", "FLIPY 1 FLIPX 2",
            "FLIPX 1 ROTATION 10", "INPLACE FLIPY 1", "INPLACE INPLACE", "FLIPY 2 > 0", "[x = 1]", "BADFIELD 3",
            "ROTATION\nFLIPX 0\nFLIPY 0 INPLACE", "INPLACE\nCLUSTER Islands\nCENTROID", 'FLIPX\n"no"')))
        for tail in tails:
            with self.subTest(tail=tail):
                src = "Broken = " + OP + " " + tail + "\nKept = Ribbon"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "KEPT")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
