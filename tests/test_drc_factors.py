"""Numeric DRC tolerance factors and their statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


BASE = "DRC TOLERANCE FACTOR"
NAR = BASE + " NAR"
HEADS = (BASE, BASE + " NOT", NAR)


class ToleranceFactors(CrossParserChecks):
    def test_ranges_and_expressions(self):
        for head in HEADS:
            for expr in ("0", "-0.01", "0.999999", "1", "(Limit / 4)", "(Limit - 1)"):
                with self.subTest(head=head, expr=expr):
                    src = "VARIABLE Limit 2\n" + head + " " + expr
                    tree, _ = self.trees(src)
                    directive = tree.statements[-1]
                    self.assertEqual(directive.keywords, head.split())
                    value, = directive.arguments
                    self.assertEqual(value.source_text, expr)
                    invalid = {"-0.01", "1", "(Limit - 1)"} if head == NAR else {"0", "-0.01"}
                    if expr in invalid:
                        code = "ratio" if head == NAR else "factor"
                        self.check(src, "semantic.drc_tolerance." + code, expr)
                    else:
                        self.check(src)
            self.check(head + " Missing", "semantic.reference.scalar_undefined", "Missing")

    def test_adjacent_statements(self):
        for head in HEADS:
            for suffix in ("LAYER Wire 7", "Next = COPY Wire", NAR + " 0.4"):
                with self.subTest(head=head, suffix=suffix):
                    prefix = head.lower() + "\r\n 0.35"
                    tree, _ = self.trees(prefix + " " + suffix)
                    first, second = tree.statements
                    self.assertEqual((first.source_text, second.source_text), (prefix, suffix))

    def test_recovery(self):
        for head in HEADS:
            for tail in ("", ' "0.2"', " 0.2 0.3", " 0.2 extra"):
                with self.subTest(head=head, tail=tail):
                    bad = head + tail
                    src = bad + "\nKeep = COPY Wire"
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, "Keep = COPY Wire"))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual((right["type"], offsets(right)), ("LayerAssignment", (len(bad)+1, len(src))))
