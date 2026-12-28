"""Wrapped partition operands, dimensions and statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


_HEAD = "X = DFM PARTITION\n"
_DIMS = " JOG 0 GAP 2 MINSIZE 1"


class DfmPartitionContracts(CrossParserChecks):
    def test_quoted_layer_and_wrapped_arithmetic(self):
        src = (_HEAD + '"GAP"\nJOG 0\n+ 2 GAPX 1\n* 2 GAPY 2 MINSIZE 0\n+ 1\n'
               'ANGLED ONLY GLOBALXY\n"JOG" OR B')
        tree, _ = self.trees(src)
        assignment, following = tree.statements
        op = assignment.expression
        self.assertIsInstance(op.operands[0], ast.StringLiteral)
        self.assertEqual(op.operands[0].value, "GAP")
        self.assertEqual([m.kind for m in op.modifiers],
                         ["JOG", "GAPX", "GAPY", "MINSIZE", "ANGLED ONLY", "GLOBALXY"])
        self.assertEqual([op.modifiers[i].arguments[0].op for i in (0, 1, 3)], ["+", "*", "+"])
        self.assertEqual(following.left.value, "JOG")

    def test_quoted_qualified_layer_round_trip(self):
        layer = 'Gap::\n"Mixed Layer"'
        tree, _ = self.trees(_HEAD + layer + _DIMS + '\n"GLOBALXY" = B')
        assignment, following = tree.statements
        operand, = assignment.expression.operands
        self.assertEqual((operand.name, operand.source_text), ("GAP::Mixed Layer", layer))
        self.assertEqual(following.source_text, '"GLOBALXY" = B')

    def test_wrapped_gap_operand_cannot_consume_next_axis(self):
        prefix = _HEAD + '"GAP" JOG 1 GAPX 1\n+ '
        self.check(prefix + "GAPY MINSIZE 1", "validation.parse_error", "+")
        tree, _ = self.trees(prefix + "GAPY::B GAPY 3 MINSIZE 1")
        _, x, y, _ = tree.statements[0].expression.modifiers
        self.assertEqual((x.arguments[0].right.name, y.kind, y.arguments[0].value), ("GAPY::B", "GAPY", 3))

    def test_invalid_continuations_preserve_next_statement(self):
        for suffix, site, following in (
            ("\n+ 2\n* CENTERED", "*", "Y = B"),
            ("\n+", "+", '"GAP" OR B'),
            ("\n* (2 + 1", "*", "Y = B"),
            (" ANGLED ONLY\n< 3", "<", "Y = B"),
            (" GLOBALXY\n+ 2", "+", "Y = B"),
            (" CENTERED\n[bad = 1]", "[", "Y = B"),
        ):
            with self.subTest(suffix=suffix):
                src = _HEAD + '"JOG"' + _DIMS + suffix + "\n" + following
                self.check(src, "validation.parse_error", site)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                bad, keep = tree.statements
                self.assertIsInstance(bad, ast.ErrorNode)
                self.assertEqual(keep.source_text, following)
                if os.getenv("SVRF_NATIVE_EXE"):
                    failed, next_node = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual((failed["type"], next_node["type"], offsets(next_node)),
                                     ("ErrorNode", type(keep).__name__, (keep.start_offset, keep.end_offset)))
