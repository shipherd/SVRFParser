"""Whole numeric-argument examples from an optional external reference."""
import os
import re
import unittest
from pathlib import Path

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import ExampleBlocks


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceMacroNumbers(CrossParserChecks):
    def test_calls_literals_variables_and_documented_rejection(self):
        import json
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        todo = json.loads((root/"toc.json").read_text(encoding="utf-8-sig"))["topics"][:]
        while todo:
            page = todo.pop()
            if page["title"] == "Macros":
                break
            todo.extend(page.get("children", ()))
        else:
            self.fail("Macro language chapter missing")
        html = ExampleBlocks(all_pre=True)
        html.feed((root/page["href"].replace("\\", "/")).read_text(encoding="utf-8"))
        blocks = ["".join(b).replace(chr(160), " ") for b in html.blocks]
        prefix = "LAYER poly 1\nLAYER metal 2\n" + blocks[1] + "\n"
        for i, want in ((5, (ast.NumberLiteral, ast.NumberLiteral)), (6, (ast.LayerRef,)),
                        (7, (ast.MacroNumericArgument,)), (8, (ast.MacroNumericArgument,)), (9, (ast.LayerRef,))):
            example = blocks[i-1]
            if i == 8:
                # The manual comments out exactly the invocation that is meant to fail.
                example, count = re.subn(r"(?m)^(\s*)//\s*(\w+\s*\{\s*CMACRO\b)", r"\1\2", example)
                self.assertEqual(count, 1)
            src = prefix + example
            tree, _ = self.trees(src)
            calls = [n for n in tree.walk() if isinstance(n, ast.MacroCall)]
            self.assertEqual(tuple(type(n.arguments[-1]) for n in calls), want)
            if i == 8:
                expr = calls[0].arguments[-1].expression
                self.assertIsInstance(expr.left, ast.LayerRef)
                self.check_diagnostics(src,[("semantic.macro.numeric_variable","error",expr.left.start_offset,expr.left.end_offset)])
            else:
                self.check(src)
