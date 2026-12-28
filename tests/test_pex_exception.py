"""PEX exception names, numeric severity settings and configuration scope."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_exception
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX EXCEPTION SEVERITY"
PREFIX = HEAD + " Check_Invalid_Values"
INVALID = "semantic.directive.invalid_value"
DUPLICATE = "semantic.pex.duplicate_exception"
SYNTAX = "validation.parse_error"


class PexExceptionTests(CrossParserChecks):
    def test_exact_head_and_spans(self):
        self.assertEqual(pex_exception.HEADS, {tuple(HEAD.split())})
        for gap in (" ", " // split\r\n  "):
            with self.subTest(gap=gap):
                key, raw = "Map_Not_Calibrated_Layer", "1.0e0"
                row = gap.join(("pEx", "ExcEPTion", "severity", key, raw))
                src = "  " + row + " // final"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, HEAD.split())
                self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(row)))
                name, value = node.arguments
                self.assertIsInstance(name, ast.TraceName)
                self.assertEqual((name.name, name.source_text), (key, key))
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual((value.value, value.source_text), (1, raw))
                for field, spelling in ((name, key), (value, raw)):
                    start = src.index(spelling)
                    self.assertEqual((field.start_offset, field.end_offset), (start, start + len(spelling)))

    def test_distinct_exceptions_and_upper_limits(self):
        limited = ("MultipleIdx_Ports_Warning", "Multi_Layer_Pin_Netlist_Connection")
        for name in limited:
            prefix = HEAD + " " + name + " "
            for value in ("0", "+1"):
                self.check(prefix + value)
            self.check(prefix + "(1 + 1)", INVALID, "(1 + 1)", strict=False)
        keys = ("Empty_After_Cleaning", "Rgate_Delta_Not_Allowed", "Check_All_Unmapped_Calibrated",
                "Check_All_Unmapped_Layer", "Ignore_Undefined_Layer", "Ignore_Unmapped_Layer",
                "Ignore_Explicit_Unmapped_Layer", "Drc_Pex_Unmap_Non_Empty_Layer",
                "Pex_Def_Map_Check", "Zero_Thickness_Layer", "Alias_Deprecation_Message")
        src = "\n".join(HEAD + " " + key + " (6 / 3)" for key in keys)
        tree, _ = self.trees(src)
        self.assertEqual(len(tree.statements), len(keys))
        self.check(src)

    def test_invalid_names_and_levels(self):
        for key in ("MissingModel", "XCELL_NOT_FOUND_OLD", "CIRCLE", "MAP_UNDEFINED"):
            src = HEAD + " " + key + " 1"
            self.trees(src)
            self.check(src, "semantic.pex.unknown_exception", key, strict=False)
        for value in ("-1", "3", "0.5", "(9 / 4)", "2\n+ 1"):
            with self.subTest(value=value):
                src = PREFIX + " " + value
                self.trees(src)
                self.check(src, INVALID, value)
        self.check(PREFIX + " 7 / 0", "semantic.numeric.domain", "7 / 0")

    def test_scalar_role_and_order(self):
        src = "VARIABLE Pex::tone 8\n" + PREFIX + "\nPex::tone / 4"
        tree, _ = self.trees(src)
        self.check(src)
        key, value = tree.statements[-1].arguments
        self.assertEqual(key.name, "Check_Invalid_Values")
        self.assertIsInstance(value, ast.BinaryOp)
        self.assertEqual((value.left.name, value.left.source_text), ("PEX::TONE", "Pex::tone"))
        self.trees(PREFIX + ' Tone::"Mode A"')
        self.check("VARIABLE cfg 3\n" + PREFIX + " cfg", INVALID, "cfg")
        self.check(PREFIX + " unknownLevel", "semantic.reference.scalar_undefined", "unknownLevel")
        self.check(PREFIX + " later\nVARIABLE LATER 1", "semantic.variable.before_definition", "later")

    def test_wrapped_severity_expressions(self):
        for expr in ("+\n1", "!\n0", "~\n1", "1 + -\n1", "MAX // split\r\n(1, 2)",
                     "1\n+ MIN\n(1, ABS\n(-\n2))", "MAX(0,\nCfg::\"Mode A\")"):
            with self.subTest(expr=expr):
                src = 'VARIABLE Cfg::"Mode A" 1\n' + PREFIX + " " + expr + "\nPEX MAGNIFY 2"
                tree, _ = self.trees(src)
                self.check(src)
                _, setting, following = tree.statements
                self.assertEqual(setting.arguments[1].source_text, expr)
                self.assertEqual(following.source_text, "PEX MAGNIFY 2")
        bad = "1 + MAX\n(1, 2)"
        self.check(PREFIX + " " + bad, INVALID, bad)

    def test_prefix_operation_after_required_value(self):
        for expr in ("1", "(2)", "1\n+ 1"):
            for tail in ("AND WireA WireB", "OR WireA WireB"):
                with self.subTest(expr=expr, tail=tail):
                    body = PREFIX + " " + expr
                    tree, _ = self.trees(body + " " + tail)
                    setting, operation = tree.statements
                    self.assertEqual((setting.source_text, operation.source_text), (body, tail))

    def test_conditional_repeats(self):
        a = PREFIX + " 0"
        b = HEAD + " CHECK_INVALID_VALUES 2"
        for suffix in (a, b):
            self.check(a + " " + suffix, DUPLICATE, suffix.split()[3], strict=False)
        branches = "#IFDEF ProfileA\n" + a + "\n#ELSE\n" + b + "\n#ENDIF"
        self.trees(branches)
        self.check(branches)
        self.check(branches + "\n" + a, DUPLICATE, "Check_Invalid_Values")
        partial = "#IFDEF ProfileA\n" + a + "\n#ENDIF\n" + b
        self.check(partial, DUPLICATE, "CHECK_INVALID_VALUES", strict=False, severity="warning")
        self.check(partial, DUPLICATE, "CHECK_INVALID_VALUES")

    def test_required_layer_severity(self):
        required = "LAYER WireB 79\nPEX MAP REQUIRED WireB\n"
        setting = HEAD + " lvs_Required_Model_Layer "
        code = "semantic.pex.required_mapping"
        self.check(required + setting + "(9 - 9)")
        self.check(required + setting + "+1", code, "WireB", strict=False, severity="warning")
        self.check(required + setting + "2", code, "WireB", strict=False)
        self.check("VARIABLE quiet 0\n" + setting + "quiet\n" + required)
        self.check(required + HEAD + " Map_Undefined_Layer 0", code, "WireB", strict=False)

    def test_adjacent_statements(self):
        body = PREFIX + " 1"
        for tail in ("PEX::exception = COPY A", "Severity::after = COPY A", "Check_Invalid_Values { COPY A }",
                     "A AND B", "LAYER After 41", "PEX MAGNIFY 1.5", HEAD + " Unmap_Undefined_Layer +2"):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    tree, _ = self.trees(body + gap + tail)
                    node, kept = tree.statements
                    self.assertEqual((node.source_text, kept.source_text), (body, tail))
                    self.assertEqual((node.end_offset, kept.start_offset), (len(body), len(body + gap)))

    def test_reject_bad_fields(self):
        for src, site in (
            (HEAD, ""), (PREFIX, ""), (HEAD + " 88 1", "88"),
            (HEAD + ' "XCELL_NOT_FOUND" 1', '"XCELL_NOT_FOUND"'),
            (HEAD + "::Outer 1", "::"), (HEAD + " Scope::Item 2", "::"),
            (PREFIX + ' "2"', '"2"'), (PREFIX + ' (1 + "x")', "("), (PREFIX + " (2 +", "("),
            (PREFIX + " (1 REGION)", "("), (PREFIX + " (1\nONLY)", "("),
            (PREFIX + " (1 + [0])", "("), (PREFIX + " ABS([1])", "ABS"),
            (PREFIX + " [ Local = COPY A ]", "["), (PREFIX + " 1, 2", ","),
            (PREFIX + " 2\n1", "1"), (PREFIX + " 0 EXTRA", "EXTRA"),
        ):
            with self.subTest(src=src):
                self.check(src, SYNTAX, site)

    def test_recovery(self):
        for bad in (HEAD, PREFIX, PREFIX + " (1 +", PREFIX + " 2\n+", PREFIX + ' "1"',
                    PREFIX + " 1 [ Inner = COPY A ]", PREFIX + " 2 extra\n3"):
            for tail in ("Keep = COPY A", "Scope::Case { COPY A }", "WireB AND WireC",
                         "PEX MAGNIFY 2", "LAYER WireB 33", HEAD + " Xcell_Not_Found +2"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, tail=tail, gap=gap):
                        self.assert_recovery(bad, gap, tail)
        for bad in (HEAD + " bad::", PREFIX + " bad::", PREFIX + " 1 extra::"):
            self.assert_recovery(bad, "\n", "Keep = COPY A")
        for bad in (PREFIX + " 1 extra::COPY", PREFIX + " (1 ONLY)", PREFIX + " ABS([1])"):
            self.assert_recovery(bad, "\n", "Keep = COPY A")
        for tail in ("LAYER After 29", "WireA AND WireB", "PEX MAGNIFY 2"):
            self.assert_recovery(PREFIX + " 1 + cfg::", "\n", tail)
            for gap in (" ", "\n"):
                self.assert_recovery(PREFIX + " MAX\n(,1)", gap, tail)
        for tail in ("3 AND 4", "(Metal) OR WireA"):
            self.assert_recovery(PREFIX + " $", " ", tail)
        for tail in ("Severity = COPY A", "Severity::out = COPY A", "Severity { COPY A }"):
            self.assert_recovery("PEX EXCEPTION", " ", tail)

    def assert_recovery(self, bad, gap, tail):
        src = bad + gap + tail
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
        self.assertEqual((error.end_offset, kept.start_offset), (len(bad), len(bad + gap)))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
            self.assertEqual((right["type"], offsets(right)),
                             (type(kept).__name__, (len(bad + gap), len(src))))
