"""Statement ownership at curve conversion fields."""

import json
import os

from svrf_parser import ast, parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.test_layout_curves import CIRCLE, SAMPLE


class LayoutCurveEdgeTests(CrossParserChecks):
    def test_missing_fields_leave_the_next_operation_intact(self):
        for stmt in (CIRCLE, SAMPLE, SAMPLE + " DEVIATION", SAMPLE + " EDGELENGTH"):
            for operation in ("1 AREA > 2", "(1) PERIMETER < 3", "M1 COPY", "1 WITH WIDTH > 2",
                              "1 SIZE BY 2", "1 AND > 2", "AUTO AREA > 2", "EDGELENGTH SIZE BY 2",
                              "AND M1 M2", "LAYOUT PRIMARY Top"):
                with self.subTest(stmt=stmt, operation=operation):
                    src = stmt + "\n" + operation
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    tree = parse(src)
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual(error.source_text, stmt)
                    self.assertEqual(kept.source_text, operation)
                    expected, = parse(operation, strict=True).statements
                    self.assertTrue(kept.structurally_equal(expected))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        self.native(src, "--strict", "--ast", rc=1)
                        self.assertEqual(json.loads(self.native(src, "--ast")),
                                         json.loads(json.dumps(tree.to_dict(False))))

    def test_complete_fields_before_prefix_and_postfix_operations(self):
        for stmt in (CIRCLE + " AUTO", CIRCLE + " 8", SAMPLE + " DEVIATION 1",
                     SAMPLE + " EDGELENGTH (1)"):
            for following in (" AND M1 M2", "\n1 AREA > 2"):
                with self.subTest(stmt=stmt, following=following):
                    tree, _ = self.trees(stmt + following)
                    directive, operation = tree.statements
                    self.assertEqual(directive.source_text, stmt)
                    self.assertEqual(operation.source_text, following.lstrip())
