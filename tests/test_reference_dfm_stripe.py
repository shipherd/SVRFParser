"""Compare the marked stripe example with the original token spans."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class StripeReference(CrossParserChecks):
    def test_worked_block(self):
        (title, (src,)), = reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={"DFM STRIPE"})
        tokens = [m for m in re.finditer(r"//[^\r\n]*|\S+", src) if not m[0].startswith("//")]
        name, _, head, _, layer, width, separation, axis, distribute, mode = tokens
        tree, _ = self.trees(src)
        assignment, = tree.statements
        op = assignment.expression
        self.assertEqual((assignment.name, op.op, op.start_offset, op.end_offset),
                         (name[0].upper(), title, head.start(), mode.end()))
        self.assertEqual([(x.start_offset, x.end_offset) for x in op.operands],
                         [layer.span(), width.span(), separation.span()])
        self.assertEqual(op.operands[0].name, layer[0].upper())
        self.assertEqual([x.value for x in op.operands[1:]], [float(width[0]), float(separation[0])])
        direction, option = op.modifiers
        self.assertEqual((direction.kind, direction.arguments, direction.start_offset, direction.end_offset),
                         (axis[0].upper(), [], *axis.span()))
        self.assertEqual((option.kind, option.start_offset, option.end_offset),
                         (distribute[0].upper(), distribute.start(), mode.end()))
        value, = option.arguments
        self.assertEqual((value.value, value.start_offset, value.end_offset), (int(mode[0]), *mode.span()))
