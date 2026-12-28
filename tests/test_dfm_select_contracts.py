import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


HEAD = "DFM PROPERTY SELECT SECONDARY "
LAYERS = "LAYER Main 1\nLAYER Copy::Side 2\nLAYER Other 3\n"


class DfmSelectContracts(CrossParserChecks):
    def test_wrapped_qualified_selection(self):
        for layer, kind in (("Main", "EDGE"), ("Copy::Side", "EXTENT_EDGE"), ("Copy::Side", "")):
            with self.subTest(layer=layer, kind=kind):
                target = layer + (":\n" + kind if kind else "")
                src = (LAYERS + "Out = " + HEAD + "Main\nCopy::Side\nOVERLAP\nMULTI\n"
                       "[ n = 1 ]\nSELECT\n" + target + "\nNOMULTI\n[ m = 2 ]\nNext = COPY Main")
                self.check(src)
                tree, _ = self.trees(src)
                assignment, following = tree.statements[-2:]
                op = assignment.expression
                self.assertEqual([x.name for x in op.operands], ["MAIN", "COPY::SIDE"])
                overlap, multi, prop, clause = op.modifiers
                self.assertEqual((overlap.kind, multi.kind, prop.name.value), ("OVERLAP", "MULTI", "n"))
                self.assertEqual((clause.target.source_text, clause.nomulti), (target, True))
                self.assertEqual(getattr(clause.target, "kind", ""), kind)
                self.assertEqual((clause.properties[0].name.value, following.name), ("m", "NEXT"))

    def test_derived_selector_and_preserve(self):
        src = LAYERS + "Out = " + HEAD + "Main Copy::Side PRESERVE SELECT\n"
        self.check(src + "Copy::Side")
        self.check(src + "Copy::Side:EXTENT", "semantic.select.option", "PRESERVE")
        self.check(src + "Main", "semantic.select.derivation", "Main")
        self.check(LAYERS + "Out = " + HEAD + "Main SELECT Other:EDGE", "semantic.select.target", "Other")

    def test_adjacent_keyword_expressions(self):
        expr = HEAD + "Main SELECT Main:EDGE"
        for name in ("NOMULTI", "SELECT", "NOMULTI::Side"):
            with self.subTest(name=name):
                src = ("R { " + expr + "\n" + name + " OR Main\n" + expr + " NOMULTI OR Main\n"
                       + expr + "\n" + name + " = COPY Main }")
                tree, _ = self.trees(src)
                first, separate, joined, last, assignment = tree.statements[0].body
                self.assertEqual((first.source_text, last.source_text), (expr, expr))
                self.assertEqual((separate.left.name, assignment.name), (name.upper(), name.upper()))
                self.assertTrue(joined.left.modifiers[-1].nomulti)

    def test_extra_selector_and_misplaced_options(self):
        for tail in (" Other", " MULTI", "\nPRESERVE", " NOMULTI [ n = 1 ]\nGLOBALXY"):
            with self.subTest(tail=tail):
                src = LAYERS + "Out = " + HEAD + "Main SELECT Main:EDGE" + tail + "\nNext = COPY Main"
                self.check(src, "validation.parse_error", tail.split()[-1])

    def test_missing_target_preserves_infix_statement(self):
        src = "R { " + HEAD + "Main SELECT\nOther OR Main }"
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        broken, following = tree.statements[0].body
        self.assertIsInstance(broken, ast.ErrorNode)
        self.assertEqual((following.op, following.left.name), ("OR", "OTHER"))
        if os.getenv("SVRF_NATIVE_EXE"):
            bad, keep = json.loads(self.native(src, "--ast"))["statements"][0]["body"]
            self.assertEqual((bad["type"], keep["op"], keep["left"]["name"]), ("ErrorNode", "OR", "OTHER"))
