"""Check the complete guarded distance-limit example from the optional reference."""

import os
from pathlib import Path
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages
from tests.test_reference_closed_contexts import _rows


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePercVoltageLimitTests(CrossParserChecks):
    def test_guarded_limit(self):
        title = "PERC VOLTAGE PROPAGATE DISTANCE LIMIT"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        src, = dict(reference_pages(root, titles={title}))[title]
        tree, _ = self.trees(src)
        self.check(src)
        enable, reset, guard = tree.statements
        option, undef, condition, definition, limit, end = _rows(src)
        self.assertIsInstance(enable, ast.Directive)
        self.assertEqual(enable.keywords, "PERC VOLTAGE DISTANCE TRACE ENABLE".split())
        self.assertEqual(enable.keywords, [t[0].upper() for t in option[:-1]])
        self.assertEqual(enable.arguments, [option[-1][0].upper()])
        self.assertEqual(enable.arguments, ["YES"])
        self.assertEqual((enable.start_offset, enable.end_offset), (option[0].start(), option[-1].end()))
        self.assertIsInstance(reset, ast.Directive)
        self.assertEqual(reset.keywords, ["#UNDEFINE"])
        self.assertEqual(reset.arguments, [undef[1][0].upper()])
        self.assertIsInstance(guard, ast.IfDef)
        self.assertEqual(guard.name, condition[1][0].upper())
        self.assertEqual(reset.arguments, [guard.name])
        self.assertFalse(guard.negated)
        self.assertEqual(guard.else_body, [])
        self.assertEqual((guard.start_offset, guard.end_offset), (condition[0].start(), end[0].end()))

        variable, node = guard.then_body
        self.assertIsInstance(variable, ast.VariableDef)
        self.assertEqual(variable.name, definition[1][0].upper())
        self.assertEqual((variable.start_offset, variable.end_offset), (definition[0].start(), definition[2].end()))
        value, = variable.values
        self.assertIsInstance(value, ast.NumberLiteral)
        self.assertEqual(value.value, float(definition[2][0]))
        self.assertEqual((value.start_offset, value.end_offset), definition[2].span())
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, title.split())
        self.assertEqual(node.keywords, [t[0].upper() for t in limit[:-1]])
        self.assertEqual((node.start_offset, node.end_offset), (limit[0].start(), limit[-1].end()))
        ref, = node.arguments
        self.assertIsInstance(ref, ast.LayerRef)
        self.assertEqual(ref.name, variable.name)
        self.assertEqual((ref.name, ref.source_text), (limit[-1][0].upper(), limit[-1][0]))
        self.assertEqual((ref.start_offset, ref.end_offset), limit[-1].span())
