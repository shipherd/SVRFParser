"""Typed PERC current-density fields, raw programs and recovery."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CD = "PERC LDL CD"
DEFAULT = CD + " CONSTRAINT"
LOCAL = CD + " Track CONSTRAINT"
DECL = "LAYER Track 63\n"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class PercCurrentDensityTests(CrossParserChecks):
    def test_numeric_fields(self):
        src = ("  perc\nldl cd\nconstraint\nvalue +.375e-2\n"
               "PERC LDL CD\nTrack\nconstraint // wrapped\n value\n0")
        self.check(src + "\nLAYER Track 63")
        tree, _ = self.trees(src)
        default, local = tree.statements
        self.assertEqual(default.keywords, DEFAULT.split())
        self.assertEqual(local.keywords, CD.split())
        self.assertEqual((default.start_offset, default.end_offset), (2, src.index("\nPERC")))
        self.assertEqual((local.start_offset, local.end_offset), (src.index("PERC"), len(src)))
        first, = default.arguments
        layer, constraint = local.arguments
        self.assertIsInstance(layer, ast.LayerRef)
        self.assertEqual((layer.name, layer.source_text), ("TRACK", "Track"))
        self.assertEqual(constraint.kind, "CONSTRAINT")
        self.assertEqual(constraint.source_text, "constraint // wrapped\n value\n0")
        second, = constraint.arguments
        for field, text, spelling in ((first, "value +.375e-2", "+.375e-2"), (second, "value\n0", "0")):
            self.assertIsInstance(field, ast.GeometryOption)
            self.assertEqual((field.kind, field.source_text), ("VALUE", text))
            number, = field.arguments
            self.assertIsInstance(number, ast.NumberLiteral)
            self.assertEqual((number.value, number.source_text), (float(spelling), spelling))

    def test_layer_spelling_and_resolution(self):
        for spelling, expected in (('layer::"Side B"', "LAYER::Side B"), ("constraint::wire", "CONSTRAINT::WIRE"),
                                   ("Value:17", "VALUE:17"), ('"via region"', "via region")):
            with self.subTest(spelling=spelling):
                stmt = CD + " " + spelling + " CONSTRAINT VALUE 8"
                tree, _ = self.trees(stmt)
                field, _ = tree.statements[0].arguments
                self.assertEqual(field.source_text, spelling)
                if spelling.startswith('"'):
                    self.assertIsInstance(field, ast.StringLiteral)
                    self.assertEqual(field.value, expected)
                else:
                    self.assertIsInstance(field, ast.LayerRef)
                    self.assertEqual(field.name, expected)
                self.check(stmt, "semantic.reference.undefined", spelling)
                self.check("LAYER " + spelling + " 18\n" + stmt)
        self.check(CD + ' "" CONSTRAINT VALUE 3', INVALID, '""')
        self.check(LOCAL + " VALUE 0", "semantic.reference.undefined", "Track", strict=False, severity="warning")

    def test_raw_program(self):
        body = ('[\n  k = [select $raw "nested ]"] // ignored ]\n'
                '  /* [ ] */ result = calculate(k, $other)\n]')
        src = DECL + LOCAL + "\n " + body + " Next = COPY Track"
        tree, _ = self.trees(src)
        self.check(src)
        _, node, following = tree.statements
        self.assertEqual(node.source_text, LOCAL + "\n " + body)
        self.assertEqual(following.source_text, "Next = COPY Track")
        _, constraint = node.arguments
        self.assertEqual(constraint.kind, "CONSTRAINT")
        script, = constraint.arguments
        self.assertIsInstance(script, ast.TvfScript)
        self.assertEqual((script.parse_status, script.body), ("opaque", []))
        self.assertEqual((script.content, script.source_text), (body, body))
        self.assertEqual((script.start_offset, script.end_offset), (src.index("["), src.rindex("]") + 1))
        self.assertIn(body, SvrfPrinter().emit(tree))

    def test_macro_reference(self):
        call = "CMACRO chooseLimit"
        src = DECL + LOCAL + "\n" + call
        self.check(src, "semantic.macro.undefined", call)
        src += "\nDMACRO chooseLimit { [ 7 ] }"
        self.check(src)
        tree, _ = self.trees(src)
        macro, = tree.statements[1].arguments[1].arguments
        self.assertIsInstance(macro, ast.MacroCall)
        self.assertEqual((macro.kind, macro.source_text), ("CMACRO", call))

    def test_constraint_program_in_macro(self):
        program = "[\n constraint Limit\n Limit = sample(3) // keep this\n]"
        definition = "DMACRO chooseLimit { " + program + " }"
        use = LOCAL + " CMACRO chooseLimit"
        for source in (DECL + use + "\n" + definition, DECL + definition + "\n" + use):
            with self.subTest(source=source):
                self.check(source)
                tree, _ = self.trees(source)
                macro, = (n for n in tree.statements if isinstance(n, ast.DMacro))
                script, = macro.body
                self.assertIsInstance(script, ast.TvfScript)
                self.assertEqual((script.parse_status, script.content), ("opaque", program))
                self.assertEqual((script.start_offset, script.end_offset),
                                 (source.index("["), source.index("]") + 1))
                self.assertIn(program, SvrfPrinter().emit(tree))

    def test_constraint_program_does_not_absorb_an_expression(self):
        source = "DMACRO other { [ constraint = 0 ] }"
        tree, _ = self.trees(source)
        self.assertIsInstance(tree.statements[0].body[0], ast.BinaryOp)
        self.check(source, "semantic.reference.undefined", "constraint")
        with self.assertRaises(ParseError):
            parse("DMACRO bad { [ CONSTRAINT Limit Limit = sample() }", strict=True)

    def test_nonnegative_limits(self):
        for prefix in (DEFAULT, DECL + LOCAL):
            for value in ("0", "+5.25", "-.125", "(-3)", "-\n 2"):
                with self.subTest(prefix=prefix, value=value):
                    src = prefix + " VALUE " + value
                    self.trees(src)
                    if "-" in value:
                        self.check(src, INVALID, value)
                    else:
                        self.check(src)

    def test_following_statements(self):
        for stmt in (DEFAULT + " VALUE 3", LOCAL + " VALUE 0", LOCAL + " [ q = f() ]",
                     LOCAL + " CMACRO chooseLimit"):
            for tail in (" Value = COPY Track", " CONSTRAINT::Next = COPY Track", " CheckA { COPY Track }",
                         "\nTrack AND Track", "\nLAYER Extra 20", " " + DEFAULT + " VALUE 1"):
                with self.subTest(stmt=stmt, tail=tail):
                    tree, _ = self.trees(stmt + tail)
                    first, following = tree.statements
                    self.assertEqual((first.source_text, following.source_text), (stmt, tail.strip()))

    def assert_recovery(self, prefix, site, tail):
        src = prefix + tail
        pos = src.index(site) if site == "[" else src.rindex(site)
        self.check_diagnostics(src, [(SYNTAX, "error", pos, pos + len(site))])
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (prefix, tail.strip()))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            self.assertEqual([offsets(n) for n in root["statements"]],
                             [(0, len(prefix)), (len(src) - len(tail.strip()), len(src))])

    def test_incomplete_fields_leave_next_statement(self):
        for prefix in (CD, CD + " Track", DEFAULT, DEFAULT + " VALUE", LOCAL, LOCAL + " VALUE", LOCAL + " CMACRO"):
            self.check(prefix, SYNTAX)
            for tail, token in ((" Keep = COPY Track", "Keep"), ("\nKeep { COPY Track }", "Keep"),
                                ("\nLAYER Extra 11", "LAYER"), ("\nBase AND Track", "Base")):
                with self.subTest(prefix=prefix, tail=tail):
                    self.assert_recovery(prefix, token, tail)
        self.assert_recovery(CD, "CONSTRAINT", " CONSTRAINT = COPY Track")
        self.assert_recovery(CD + " Track", "CONSTRAINT", " CONSTRAINT { COPY Track }")
        self.assert_recovery(DEFAULT, "VALUE", " VALUE = COPY Track")

    def test_bad_fields_and_programs(self):
        for prefix, token in (
            (CD + " Route::", "::"), (CD + " 42 CONSTRAINT VALUE 0", "42"),
            (LOCAL + " CMACRO group::proc:", ":"), (DEFAULT + " VALUE bad::", "::"),
            (CD + " Track\n VALUE 2", "VALUE"), (DEFAULT + " [ junk = 1 ]", "["),
            (DEFAULT + ' VALUE "5"', '"5"'), (DEFAULT + " VALUE countX", "countX"),
            (LOCAL + " VALUE 3\nVALUE 4", "VALUE"), (LOCAL + " []", "["),
            (LOCAL + " [\n ]", "["), (LOCAL + " [ localVar = estimate(x)", "["),
            (LOCAL + " [ localVar = [ inner ]", "["), (LOCAL + " VALUE 1 [ x = 1\n y = 2 ]", "["),
            (LOCAL + " [ result = 5 ] VALUE 6", "VALUE"), (LOCAL + " VALUE 7 11", "11"),
        ):
            with self.subTest(prefix=prefix):
                self.assert_recovery(prefix, token, "\nKeep = COPY Track")
        self.assert_recovery(LOCAL + " [", "[", " Keep = COPY Track")
        self.assert_recovery(LOCAL + " VALUE 3 garbage", "garbage", " Keep = COPY Track")
