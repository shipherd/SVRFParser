"""Structured reduction syntax, source preservation and validation."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class ReductionTests(CrossParserChecks):
    def test_device_selector_and_computation(self):
        src = ('LVS REDUCE "Part" ("Case") SERIES d1 d2 YES CELL LIST Region\r\n'
               '[ TOLERANCE W(a) 0 V 1 TOLERANCE STRING Label VALUE W(a) >= -2\r\n'
               'EFF x, Y EFFECTIVE STR z WARN // keep this comment\r\n'
               'x = SUM(W)\r\nY = COUNT()\r\nz = EQUAL(Label)\r\n]')
        tree, _ = self.trees(src)
        directive, = tree.statements
        device, mode, switch, cells, raw = directive.arguments
        self.assertEqual((device.component_type.value, device.component_subtype.value), ("Part", "Case"))
        self.assertEqual((mode.kind, [p.name for p in mode.arguments]), ("SERIES", ["d1", "d2"]))
        self.assertEqual((switch.kind, cells.kind, cells.arguments[0].name), ("YES", "CELL LIST", "Region"))
        block = directive.property_block
        self.assertEqual(raw, src[src.index("["):])
        self.assertEqual(raw, block.source_text)
        self.assertEqual(block.properties, ["X", "Y", "Z"])
        self.assertEqual([x.kind for x in block.controls], ["TOLERANCE", "TOLERANCE STRING", "VALUE",
                                                               "EFFECTIVE", "EFFECTIVE STRING", "WARN"])
        first, second = block.controls[0].arguments
        self.assertEqual((first.property_name.name, first.parameter.name, first.value.value), ("W", "a", 0))
        self.assertEqual((first.source_text, second.source_text), ("W(a) 0", "V 1"))
        label, = block.controls[1].arguments
        self.assertIsNone(label.value)
        test, = block.controls[2].arguments
        self.assertEqual((test.operator, test.value.value, test.value.source_text), (">=", -2, "-2"))
        self.assertEqual([n.expression.name for n in block.body], ["SUM", "COUNT", "EQUAL"])
        self.check(src)

    def test_split_options_and_other_modes(self):
        src = "LVS REDUCE SPLIT GATES YES SEMI ALSO SAME ORDER WITHIN TOLERANCE MIX TYPES SP ALSO"
        root, _ = self.trees(src)
        self.assertEqual([x.kind for x in root.statements[0].arguments],
                         ["YES", "SEMI ALSO", "SAME ORDER", "WITHIN TOLERANCE", "MIX TYPES", "SP ALSO"])
        self.check(src)
        for tail in ("R SERIES POS NEG", "MN(model) SPLIT GATES NO", "Q SERIES COLLECTOR E YES",
                     "PARALLEL MOS NO", "SERIES CAPACITORS YES", "SEMI SERIES MOS YES"):
            with self.subTest(tail=tail):
                self.trees("LVS REDUCE " + tail)
                self.check("LVS REDUCE " + tail)

    def test_property_body_conditionals(self):
        src = ("LVS REDUCE M PARALLEL [ EFFECTIVE X DEBUG 1-4 WARN\n"
               "IF (COUNT() > 0) X = SUM(W)\nELSE X = 0 ]\nLAYER Base 1")
        root, _ = self.trees(src)
        directive, layer = root.statements
        self.assertIsInstance(directive.property_block.controls[1], ast.DeviceDebug)
        self.assertIsInstance(directive.property_block.body[0], ast.IfExpr)
        self.assertEqual(layer.name, "BASE")
        self.check(src)

    def test_control_and_parameter_constraints(self):
        for body, code, site in (
            ("TOLERANCE X -1", "tolerance", "-1"),
            ("TOLERANCE W 0 TOLERANCE L 0", "repeated", "TOLERANCE L 0"),
            ("TOLERANCE W(g) 0 w(G) 1", "duplicate_test", "w(G) 1"),
            ("TOLERANCE W 0 TOLERANCE STRING w", "duplicate_test", "w"),
            ("VALUE X > 0 x < 5", "duplicate_test", "x < 5"),
            ("VALUE X > 0 TOLERANCE W 0", "order", "TOLERANCE W 0"),
            ("WARN", "order", "WARN"),
            ("EFFECTIVE W, w W = SUM(W)", "duplicate_property", "w"),
            ("EFFECTIVE X, Y X = MAX(W)", "unassigned", "Y"),
            ("EFF X X = COUNT(W)", "function_arity", "COUNT(W)"),
            ("EFF X X = SUM()", "function_arity", "SUM()"),
            ("X = SUM(W)", "program", "X = SUM(W)"),
            ("\r\nX = SUM(W)\r\n\r\n", "program", "X = SUM(W)"),
        ):
            with self.subTest(body=body):
                self.check("LVS REDUCE M PARALLEL [ " + body + " ]", "semantic.reduce." + code, site)
        self.check("LVS REDUCE M PARALLEL [ TOLERANCE W 0 W(a) 1 W(b) 2 VALUE W >= 0 ]")

    def test_header_constraints(self):
        for tail, code, site in (
            ("R SERIES P POS YES", "duplicate_pin", "POS"),
            ("MN SERIES G D NO", "pin", "G"),
            ("Custom SERIES pin PIN", "duplicate_pin", "PIN"),
            ("M SPLIT GATES YES CELL LIST Top", "cell_scope", "CELL LIST Top"),
            ("M PARALLEL NO CELL LIST Top", "disabled", "CELL LIST Top"),
            ("SERIES MOS NO [ VALUE W > 1 ]", "disabled", "[ VALUE W > 1 ]"),
            ("SPLIT GATES YES SAME ORDER SAME ORDER", "repeated", "SAME ORDER"),
        ):
            with self.subTest(tail=tail):
                self.check("LVS REDUCE " + tail, "semantic.reduce." + code, site)

    def test_strict_syntax_errors(self):
        for tail, site in (
            ("R SERIES P NO", "NO"), ("M SPLIT YES", "YES"), ("PARALLEL MOS MAYBE", "MAYBE"),
            ("M PARALLEL YES [ ]", "]"), ("M PARALLEL [ VALUE x 2 ]", "2"),
            ("M PARALLEL [ EFF X, ]", "]"), ("M PARALLEL [ EFF W W = SUM(W)", "["),
            ("M PARALLEL [ EFF W W = SUM(W) ] [ VALUE x > 2 ]", "["),
        ):
            with self.subTest(tail=tail):
                self.check("LVS REDUCE " + tail, "validation.parse_error", site)

    def test_bad_program_does_not_leak_assignments(self):
        for program in ("[ TOLERANCE W EFFECTIVE W\nW = SUM(W) ]", "[ VALUE X 2 ]", "[ EFF X, ]"):
            with self.subTest(program=program):
                src = "LVS REDUCE M(core) PARALLEL YES " + program + "\nLAYER Base 1"
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                bad, layer = tree.statements
                self.assertIsInstance(bad, ast.ErrorNode)
                self.assertEqual(bad.source_text, src[:src.index("]")+1])
                self.assertEqual(layer.name, "BASE")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
