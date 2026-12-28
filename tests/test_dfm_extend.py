"""Extension spec names, enclosure fields and statement ownership."""

import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


_HEAD = "DFM EXPAND ENCLOSURE ViaCore Track"
_DISTANCES = ("LINEENDMAX 7", "SIDE 2", "LINE 3", "END 4", "SPACE 5", "STEP 1")
_EXPANSION = _HEAD + " " + " ".join(_DISTANCES)


class DfmExtendTests(CrossParserChecks):
    def test_names_colors_and_following_definitions(self):
        for spec, kind, text in (('"Mixed Plan"', ast.StringLiteral, "Mixed Plan"),
                                 ("Library::PlanX", ast.TraceName, "Library::PlanX")):
            for suffix in ("", "\ncolor_a", " COLOR_B"):
                with self.subTest(spec=spec, color=suffix):
                    body = "DFM EXTEND " + spec + suffix
                    tree, _ = self.trees("Result = " + body + "\nCOLOR_A = Track")
                    result, following = tree.statements
                    op = result.expression
                    self.assertIsInstance(op, ast.DRCOp)
                    self.assertEqual((op.op, op.source_text, op.constraints), ("DFM EXTEND", body, []))
                    arg, = op.operands
                    self.assertIsInstance(arg, kind)
                    self.assertEqual(arg.source_text, spec)
                    self.assertEqual(arg.value if kind is ast.StringLiteral else arg.name, text)
                    if suffix:
                        flag, = op.modifiers
                        self.assertIsInstance(flag, ast.GeometryOption)
                        self.assertEqual((flag.kind, flag.arguments, flag.source_text),
                                         (suffix.strip().upper(), [], suffix.strip()))
                    else:
                        self.assertEqual(op.modifiers, [])
                    self.assertEqual(following.name, "COLOR_A")

    def test_compound_and_repeated_spacing_fields(self):
        body = (_HEAD + "\nSIDEMAX (Reach + 1) SIDE 2 LINE 3 END 4 LIMITSIDES\n"
                "SPACE 5 CONNECTED STEP Delta MAINTAIN\nSPACING\n"
                "SPACING (Gap / 2) MetalA PERPENDICULAR\nALSO\nSPACING 6 MetalB")
        tree, _ = self.trees("Result = " + body + "\nSPACING = Track")
        result, following = tree.statements
        self.assertEqual(following.name, "SPACING")
        op = result.expression
        self.assertEqual((op.op, op.source_text, op.constraints), ("DFM EXPAND ENCLOSURE", body, []))
        self.assertEqual([(type(x), x.name) for x in op.operands],
                         [(ast.LayerRef, "VIACORE"), (ast.LayerRef, "TRACK")])
        self.assertTrue(all(isinstance(x, ast.GeometryOption) for x in op.modifiers))
        self.assertEqual([x.kind for x in op.modifiers],
                         ["SIDEMAX", "SIDE", "LINE", "END", "LIMITSIDES", "SPACE", "CONNECTED", "STEP",
                          "MAINTAIN SPACING", "SPACING", "SPACING"])
        maximum, side, line, end, limit, space, connected, step, maintain, first, second = op.modifiers
        self.assertEqual(maximum.arguments[0].op, "+")
        self.assertEqual([f.arguments[0].value for f in (side, line, end, space)], [2, 3, 4, 5])
        self.assertEqual(step.arguments[0].name, "DELTA")
        self.assertEqual([f.arguments for f in (limit, connected, maintain)], [[], [], []])
        self.assertEqual(maintain.source_text, "MAINTAIN\nSPACING")
        self.assertEqual(first.source_text, "SPACING (Gap / 2) MetalA PERPENDICULAR\nALSO")
        distance, layer, direction = first.arguments
        self.assertEqual((distance.op, distance.left.name, layer.name), ("/", "GAP", "METALA"))
        self.assertIsInstance(direction, ast.GeometryOption)
        self.assertEqual((direction.kind, direction.arguments, direction.source_text),
                         ("PERPENDICULAR ALSO", [], "PERPENDICULAR\nALSO"))
        width, other = second.arguments
        self.assertEqual((second.source_text, width.value, other.name), ("SPACING 6 MetalB", 6, "METALB"))

    def test_rule_body_preserves_options_and_next_operation(self):
        for pair in (("NOTCH 0", "SPACE 5"), ("SPACE 5", "NOTCH 0")):
            with self.subTest(pair=pair):
                body = _EXPANSION.replace("SPACE 5", "\n".join(pair))
                tree, _ = self.trees("CheckOne {\n" + body + "\nTrack AND ViaCore\n}")
                block, = tree.statements
                op, following = block.body
                self.assertEqual(op.source_text, body)
                self.assertEqual([f.source_text for f in op.modifiers], [*_DISTANCES[:4], *pair, "STEP 1"])
                self.assertEqual(following.op, "AND")

    def test_wrapped_heads_and_qualified_names(self):
        expand = ("DFM EXPAND\nENCLOSURE\nMask\nTrack\nLINEENDMAX 7 SIDE 2 LINE 3 END 4 "
                  "SPACE 5 STEP Params::Small")
        extend = "DFM\nEXTEND Color_A::Plan\nCOLOR_B"
        tree, _ = self.trees("Expanded = " + expand + "\nSelected = " + extend + "\nSTEP = Track")
        first, second, following = tree.statements
        self.assertEqual(first.expression.source_text, expand)
        self.assertEqual([x.name for x in first.expression.operands], ["MASK", "TRACK"])
        step = first.expression.modifiers[-1]
        self.assertEqual((step.kind, step.arguments[0].name), ("STEP", "PARAMS::SMALL"))
        self.assertEqual(second.expression.source_text, extend)
        spec, = second.expression.operands
        self.assertIsInstance(spec, ast.TraceName)
        self.assertEqual(spec.name, "Color_A::Plan")
        self.assertEqual([x.kind for x in second.expression.modifiers], ["COLOR_B"])
        self.assertEqual(following.name, "STEP")

    def test_missing_conflicting_and_extra_fields(self):
        cases = ["DFM EXTEND", 'DFM EXTEND ""', "DFM EXTEND COLOR_A", "DFM EXTEND Plan Other",
                 "DFM EXTEND Plan COLOR_A\nCOLOR_B", "DFM EXTEND Plan COLOR_B COLOR_B",
                 _HEAD, _HEAD + " LINEENDMAX", _EXPANSION.replace("Track ", ""),
                 _EXPANSION.replace("SIDE 2", 'SIDE "bad"'), _EXPANSION.replace("END 4", "END")]
        for field in _DISTANCES:
            cases.extend((_EXPANSION.replace(" " + field, ""), _EXPANSION + " " + field))
        cases.extend(_EXPANSION + " " + tail for tail in (
            "SIDEMAX 9", "NOTCH 1 CONNECTED", "CONNECTED NOTCH 1", "LIMITSIDES\nLIMITSIDES",
            "MAINTAIN", "MAINTAIN SPACING MAINTAIN SPACING", "SPACING 3", "SPACING 1 MetalA PERPENDICULAR",
            "SPACING 1 MetalA ALSO", "PERPENDICULAR ALSO", "Extra", "23"))
        for body in cases:
            with self.subTest(body=body):
                src = "Broken = " + body + "\nKeep = Track"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
