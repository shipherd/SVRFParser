import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class DfmRectangleTests(CrossParserChecks):
    def operation(self, text):
        tree, _ = self.trees("Result = " + text + "\nKeep = Result")
        result, following = tree.statements
        op = result.expression
        self.assertIsInstance(op, ast.DRCOp)
        self.assertEqual((op.source_text, op.constraints, following.name), (text, [], "KEEP"))
        self.assertTrue(all(isinstance(f, ast.GeometryOption) for f in op.modifiers))
        return op

    def test_array_dimensions_offsets_and_spacing(self):
        op = self.operation('dfm rectangles Tile "WidthX" (Pitch + 1) 3 "gap Y"\n'
                            'resgrid 4 6 offset "ShiftX" 0 maintain\nspacing region nowarn')
        self.assertEqual(op.op, "DFM RECTANGLES")
        layer, width, height, xgap, ygap = op.operands
        self.assertEqual((layer.name, height.op, xgap.value), ("TILE", "+", 3))
        grid, offset, spacing, quiet = op.modifiers
        self.assertEqual([f.kind for f in op.modifiers], ["RESGRID", "OFFSET", "MAINTAIN SPACING REGION", "NOWARN"])
        self.assertEqual([x.value for x in grid.arguments], [4, 6])
        self.assertEqual((offset.arguments[1].value, spacing.source_text, quiet.arguments),
                         (0, "maintain\nspacing region", []))
        for value, name in ((width, "WidthX"), (ygap, "gap Y"), (offset.arguments[0], "ShiftX")):
            self.assertIsInstance(value, ast.DfmPropertyLabel)
            self.assertEqual((value.name, value.source_text), (name, '"' + name + '"'))
        single = self.operation('DFM RECTANGLES Base 2 3 4 RESGRID OFFSET 1 MAINTAIN SPACING')
        self.assertEqual([len(x.arguments) for x in single.modifiers], [0, 1, 0])
        self.assertEqual(single.modifiers[-1].kind, "MAINTAIN SPACING")

    def test_max_repeat_owns_count_and_tag(self):
        repeat = 'repeat GapX 2\nnrepeats all TAG "PassId"'
        op = self.operation("dfm rectangles (Tile OR Patch) max resgrid minsize 0 2 " + repeat + " filterx 9 nowarn")
        self.assertEqual([f.kind for f in op.modifiers], ["MAX", "RESGRID", "MINSIZE", "REPEAT", "FILTERX", "NOWARN"])
        self.assertEqual(len(op.operands), 1)
        self.assertEqual(op.operands[0].op, "OR")
        self.assertEqual([x.value for x in op.modifiers[2].arguments], [0, 2])
        group = op.modifiers[3]
        self.assertEqual(group.source_text, repeat)
        x, y, count, tag = group.arguments
        self.assertEqual((x.name, y.value, count.kind, count.source_text), ("GAPX", 2, "NREPEATS", "nrepeats all"))
        self.assertEqual((count.arguments[0].kind, count.arguments[0].source_text), ("ALL", "all"))
        self.assertEqual((tag.kind, tag.source_text), ("TAG", 'TAG "PassId"'))
        self.assertIsInstance(tag.arguments[0], ast.DfmPropertyLabel)
        self.assertEqual(tag.arguments[0].name, "PassId")
        other = self.operation("DFM RECTANGLES Tile MAX REPEAT 1 NREPEATS 3 FILTERY 4")
        self.assertEqual(other.modifiers[1].arguments[1].arguments[0].value, 3)
        self.assertEqual(other.modifiers[-1].kind, "FILTERY")

    def test_wrapped_inputs_and_canonical_output(self):
        for sep in (" ", "\n", "\r\n // next\r\n "):
            with self.subTest(separator=sep):
                stamp = self.operation(sep.join(("dfm", "stamp", "Mask", "by", '"Key A"')))
                self.assertEqual(stamp.operands[0].name, "MASK")
                by, = stamp.modifiers
                self.assertEqual((by.kind, by.source_text), ("BY", "by" + sep + '"Key A"'))
                self.assertIsInstance(by.arguments[0], ast.DfmPropertyLabel)
                self.assertEqual(SvrfPrinter().emit(stamp), 'DFM STAMP MASK BY "Key A"')
                remove = self.operation(sep.join(("dfm", "remove", "edge", "Mask", "0", "DepthX", "nonotch", "nohole")))
                self.assertEqual([x.source_text for x in remove.operands], ["Mask", "0", "DepthX"])
                self.assertEqual([x.kind for x in remove.modifiers], ["NONOTCH", "NOHOLE"])
                self.assertEqual(SvrfPrinter().emit(remove), "DFM REMOVE EDGE MASK 0 DEPTHX NONOTCH NOHOLE")

    def test_following_infix_and_keyword_definitions(self):
        for body, word in (("DFM RECTANGLES Tile MAX REPEAT 3", "TAG"),
                           ("DFM RECTANGLES Tile 1 2 3 MAINTAIN SPACING", "REGION"),
                           ("DFM RECTANGLES Tile 1 2 3", "OFFSET"),
                           ('DFM STAMP Tile BY "Index"', "BY"), ("DFM REMOVE EDGE Tile 1", "NOHOLE")):
            with self.subTest(word=word):
                tree, _ = self.trees("R { " + body + "\n" + word + " OR Tile\n" + word + " = Tile }")
                op, union, definition = tree.statements[0].body
                self.assertEqual((op.source_text, union.op, definition.name), (body, "OR", word))
                tree, _ = self.trees("R { " + body + " OR Tile }")
                self.assertEqual(tree.statements[0].body[0].left.source_text, body)

    def test_invalid_fields_preserve_next_definition(self):
        array = "RECTANGLES Tile 1 2 3 "
        largest = "RECTANGLES Tile MAX "
        for tail in (
            "RECTANGLES", "RECTANGLES Tile 1 2", "RECTANGLES Tile 1 2 OFFSET 3", "RECTANGLES Tile 1 2\nNOWARN",
            "RECTANGLES (Tile OR Patch", "RECTANGLES Tile 1 (Pitch + 2", largest + "REPEAT (Gap + 2",
            *(array + s for s in ("4 5", "MAX", "RESGRID 2", 'RESGRID "g" 2', "OFFSET", "OFFSET 1 2 3",
                                  "MAINTAIN REGION", "REGION", "REPEAT 1", "MINSIZE 0 0", "NOWARN NOWARN")),
            *(largest + s for s in ("MAX", "OFFSET 2", "MINSIZE 2", "REPEAT", "NREPEATS 1", 'TAG "X"',
                                    "REPEAT 1 NREPEATS", "REPEAT 1 TAG name", "REPEAT 2 REPEAT 2",
                                    'REPEAT "gap"', "FILTERY", "FILTERX 2 FILTERY 3")),
            "STAMP", "STAMP Tile", "STAMP Tile BY", "STAMP Tile BY name", "STAMP Tile BY\nname", 'STAMP Tile BY ""',
            'STAMP Tile BY "x" BY "y"', "REMOVE EDGE Tile", "REMOVE EDGE Tile NONOTCH",
            'STAMP Tile BY "x" [bad = 1]', 'REMOVE EDGE Tile "gap"', "REMOVE EDGE Tile (Gap + 1",
            "REMOVE EDGE Tile 1 2 3", "REMOVE EDGE Tile 1 NOHOLE NOHOLE", "REMOVE EDGE Tile 1 < 3",
        ):
            with self.subTest(tail=tail):
                src = "Broken = DFM " + tail + "\nTAG = Tile"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "TAG")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
