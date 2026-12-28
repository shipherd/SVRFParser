"""Text control names, statement ownership and error recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.test_text_controls import DEPTH_HEADS, LAYER_HEADS


class TextControlBoundaries(CrossParserChecks):
    def test_quoted_and_qualified_layers(self):
        names = ['"TEXT"::Part', 'IGNORE::"Port X"', '"IGNORE"']
        prefix = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(names, 1))
        for head in (*LAYER_HEADS, "DRC MAP TEXT LAYER IGNORE"):
            with self.subTest(head=head):
                row = head + " // wrap\r\n " + " ".join(names)
                src = prefix + row + "\nTEXT\nDEPTH ALL"
                tree, _ = self.trees(src)
                self.check(src)
                node, following = tree.statements[-2:]
                self.assertEqual((node.source_text, following.source_text), (row, "TEXT\nDEPTH ALL"))
                args = node.arguments[0].arguments if head.endswith("IGNORE") else node.arguments
                self.assertEqual([a.source_text for a in args], names)
                self.assertEqual([a.name for a in args[:2]], ["TEXT::PART", "IGNORE::Port X"])
                self.assertIsInstance(args[2], ast.StringLiteral)

    def test_qualified_depth_variables(self):
        for name, suffix in (('"PRIMARY"::Count', ""), ('ALL::"Depth X"', "\n+ 1")):
            with self.subTest(name=name):
                src = f"VARIABLE {name} 2\nTEXT DEPTH {name}{suffix}\nPORT\nDEPTH PRIMARY"
                tree, _ = self.trees(src)
                self.check(src)
                var, depth, following = tree.statements
                value, = depth.arguments
                ref = value.left if suffix else value
                self.assertEqual((ref.name, ref.source_text), (var.name, name))
                self.assertEqual(following.keywords, ["PORT", "DEPTH", "PRIMARY"])

    def test_independent_operations(self):
        for row, tail in (
            ('TEXT LAYER "AND"', "AND 1 2"),
            ("DRC MAP TEXT LAYER IGNORE 7", "OR 1 2"),
            ("DRC MAP TEXT LAYER 7", "IGNORE AND 2"),
            ("DRC MAP TEXT LAYER 7 IGNORE 8", "IGNORE AND 2"),
            ("PORT LAYER TEXT 7", "(1 AND 2) OR 3"),
            ("TEXT DEPTH 2", '"TEXT" AND 1'),
            ("PORT DEPTH ALL", "1 AND 2"),
        ):
            for gap in (" ", " // next\r\n "):
                with self.subTest(row=row, gap=gap, tail=tail):
                    tree, _ = self.trees(row + gap + tail)
                    control, operation = tree.statements
                    self.assertEqual((control.source_text, operation.source_text), (row, tail))
                    self.assertIsInstance(operation, ast.BinaryOp)

    def test_recovery_before_wrapped_command(self):
        tail = "PORT\nLAYER TEXT 7"
        for bad in (*DEPTH_HEADS, "TEXT DEPTH 1 +", "PORT DEPTH 1\n+", "TEXT DEPTH ALL\n2",
                    "PORT DEPTH 1\nPRIMARY", "TEXT DEPTH ALL::", "TEXT LAYER A::", "TEXT LAYER 1 +",
                    'PORT LAYER TEXT "TEXT"::', "DRC MAP TEXT LAYER IGNORE"):
            for gap in (" ", " // next\r\n "):
                with self.subTest(bad=bad, gap=gap):
                    src = bad + gap + tail
                    tree, issues = parse_with_diagnostics(src)
                    self.assertEqual(len(issues), 1)
                    error, following = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, following.source_text), (bad, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
