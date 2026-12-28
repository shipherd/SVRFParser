import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


DEFS = "LAYER Tile 4\nLAYER Patch 5\nVARIABLE PitchX .5\nVARIABLE NullX 0\n"


class DfmShiftTests(CrossParserChecks):
    def operation(self, body):
        src = DEFS + "Moved = " + body + "\nKeep = Tile"
        tree, _ = self.trees(src)
        self.check(src)
        moved, following = tree.statements[-2:]
        op = moved.expression
        self.assertIsInstance(op, ast.DRCOp)
        self.assertEqual((op.op, op.source_text, op.constraints, following.name), ("DFM SHIFT", body, [], "KEEP"))
        self.assertEqual(len(op.operands), 1)
        by, = op.modifiers
        self.assertIsInstance(by, ast.GeometryOption)
        self.assertEqual((by.kind, len(by.arguments)), ("BY", 2))
        return op

    def test_property_labels_and_wrapped_fields(self):
        words = ("dfM", "shIft", "Tile", "bY", '"By"', '"move Y"')
        for sep in (" ", "\n", "\r\n // wrap\r\n "):
            with self.subTest(separator=sep):
                op = self.operation(sep.join(words))
                layer, = op.operands
                self.assertIsInstance(layer, ast.LayerRef)
                self.assertEqual((layer.name, layer.source_text), ("TILE", "Tile"))
                by, = op.modifiers
                self.assertEqual(by.source_text, sep.join(words[3:]))
                for arg, text in zip(by.arguments, words[4:]):
                    self.assertIsInstance(arg, ast.DfmPropertyLabel)
                    self.assertEqual((arg.name, arg.source_text), (text[1:-1], text))
                self.assertEqual(SvrfPrinter().emit(op), 'DFM SHIFT TILE BY "By" "move Y"')

    def test_mixed_offsets_and_numeric_expressions(self):
        op = self.operation('dfm shift (Tile OR Patch) by "MoveX" (-PitchX)')
        self.assertEqual(op.operands[0].op, "OR")
        x, y = op.modifiers[0].arguments
        self.assertEqual((x.name, y.op, y.operand.name, y.source_text), ("MoveX", "-", "PITCHX", "(-PitchX)"))
        op = self.operation('DFM SHIFT Tile BY PitchX+1 "0"')
        x, y = op.modifiers[0].arguments
        self.assertEqual((x.op, x.left.name, x.right.value, y.name), ("+", "PITCHX", 1, "0"))
        for sep in (" ", "\n"):
            op = self.operation("DFM SHIFT Tile BY (-.25)" + sep + "+2")
            x, y = op.modifiers[0].arguments
            self.assertEqual((x.value, x.source_text, y.op, y.operand.value, y.source_text), (-.25, "(-.25)", "+", 2, "+2"))
        op = self.operation("DFM SHIFT 0 BY 0 abs(-2)")
        self.assertEqual((op.operands[0].value, op.modifiers[0].arguments[1].name), (0, "ABS"))

    def test_infix_definitions_and_longer_head(self):
        body = 'DFM SHIFT Tile BY "Lo" 0'
        src = ("R { " + body + " OR Patch\n" + body + "\nBY OR Tile\nBY = Patch\n"
               "DFM SHIFT EDGE (DFM DIRECTION Tile UP) INSIDE BY 1\n}")
        tree, _ = self.trees(src)
        union, shift, separate, following, edge = tree.statements[0].body
        self.assertEqual((union.op, union.left.source_text, shift.source_text), ("OR", body, body))
        self.assertEqual((separate.left.name, following.name, edge.op), ("BY", "BY", "DFM SHIFT EDGE"))

    def assert_recovery(self, tail, following="Keep = Tile"):
        src = "Broken = DFM SHIFT " + tail + "\n" + following
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        broken, keep = tree.statements
        self.assertIsInstance(broken, ast.ErrorNode)
        self.assertEqual(keep.source_text, following)
        if os.getenv("SVRF_NATIVE_EXE"):
            self.native(src, "--strict", "--ast", rc=1)
            bad, good = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((bad["type"], good["type"], offsets(good)),
                             ("ErrorNode", type(keep).__name__, (keep.start_offset, keep.end_offset)))

    def test_reject_malformed_fields(self):
        for tail in ("BY 1 2", "Tile 1 2", "Tile\n1 2", "(Tile OR Patch", "Tile BY 1", 'Tile BY "X"',
                     *("Tile BY " + pair for pair in (
                         '"" 1', '1 ""', "1+2", "-1 0", "1 -2", '"X" -3', "BY 2 3", "1 BY 2", "1 2 BY 3 4",
                         "1 2\nBY 3 4", "1 2 3", "1 2 BADFIELD", "1 2 > 3", '1 "Y" + 2', "1 (PitchX + 1",
                         "1 2 [bad=1]", "1 [bad=1]", "1 2 +", "1\n3 +"))):
            with self.subTest(tail=tail):
                self.assert_recovery(tail)

    def test_missing_fields_keep_independent_statements(self):
        for tail in ("", "Tile", "Tile BY", 'Tile BY "X"', "Tile BY 1 +"):
            for following in ("BY = Tile", "BY { COPY Tile }", "Patch OR Tile", "COPY Tile"):
                with self.subTest(tail=tail, following=following):
                    self.assert_recovery(tail, following)

    def test_layer_and_scalar_diagnostics(self):
        for tail, code, site in (
            ("Missing BY 1 0", "reference.undefined", "Missing"),
            ('Tile BY Missing "MoveY"', "reference.scalar_undefined", "Missing"),
            ('Tile BY "Other" Unknown', "reference.scalar_undefined", "Unknown"),
            ("Tile BY (1 / NullX) 0", "numeric.domain", "(1 / NullX)"),
            ("Tile BY 0 sqrt(-1)", "numeric.domain", "sqrt(-1)"),
            ("Tile BY 0 abs(1,2)", "numeric.arity", "abs(1,2)"),
            ("Tile BY 0 (Tile OR Patch)", "numeric.expression", "(Tile OR Patch)"),
            ("(1/0) BY 2 0", "numeric.domain", "(1/0)"),
            *((x + " BY 1 2", "dfm_shift.layer_kind", x) for x in ("1048576", "(-1)", ".25", "PitchX")),
        ):
            with self.subTest(tail=tail):
                self.check(DEFS + "Moved = DFM SHIFT " + tail, "semantic." + code, site)

    def test_output_kind_direct_and_through_alias(self):
        src = DEFS + "PolyA = COPY Tile\nSideA = DFM DIRECTION Tile UP\nFaultA = EXTERNAL Tile < 1\n"
        for layer, good, bad in (("Tile", "SELECT POLYGONS", "EDGE"), ("PolyA", "SELECT POLYGONS", "EDGE"),
                                 ("SideA", "CLUSTER", "SELECT POLYGONS"), ("FaultA", "EDGE", "CLUSTER")):
            expr = 'DFM SHIFT ' + layer + ' BY 0 "dY"'
            for site in ("Held", "(" + expr + ")"):
                with self.subTest(layer=layer, site=site):
                    probe = src + "Moved = " + expr + "\nHeld = Moved\nProbe = DFM COPY " + site + " "
                    self.check(probe + good)
                    self.check(probe + bad, "semantic.dfm_copy.layer_kind", site)
