"""Literal multiplier names, declaration boundaries and error recovery."""

import json
import os

from svrf_parser import ast, lvs_spice_multiplier, parse, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "LVS SPICE MULTIPLIER NAME"
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"


class LvsSpiceMultiplierTests(CrossParserChecks):
    def test_literal_names_and_source_spans(self):
        fields = (
            ("GainKey", ast.TraceName("GainKey")),
            ("'LAYOUT'", ast.StringLiteral("LAYOUT")),
            ('"007"', ast.StringLiteral("007")),
            ('"Key with // spaces"', ast.StringLiteral("Key with // spaces")),
            (r'"x\"y"', ast.StringLiteral('x"y')),
            ('"a=b?*"', ast.StringLiteral("a=b?*")),
            ("LVS::Trace", ast.TraceName("LVS::Trace")),
            ("Source:\nMiXeD", ast.TraceName("Source:MiXeD")),
            ('Layout /* mid */\n:: "Plot A":06', ast.TraceName('Layout::"Plot A":06')),
            ('"Base A"::Layer', ast.TraceName('"Base A"::Layer')),
        )
        body = "lVs /* gap */ SPICE\nmultiplier Name\n " + " // more\r\n ".join(s for s, _ in fields)
        src = "  " + body + " // done\nLAYER KeepX 83"
        tree, _ = self.trees(src)
        self.check(src)
        node, kept = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual((node.keywords, node.source_text, kept.name), (HEAD.split(), body, "KEEPX"))
        self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
        contexts = annotate_expression_contexts(tree)
        roles = list(lvs_spice_multiplier.fields(node))
        self.assertEqual(roles, [("literal", arg) for arg in node.arguments])
        for arg, (raw, expected) in zip(node.arguments, fields, strict=True):
            self.assertTrue(arg.structurally_equal(expected), raw)
            self.assertEqual(contexts.semantic_context_for(arg), "literal")
            self.assertEqual(arg.source_text, raw)
            self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw)+len(raw)))

    def test_accumulation_preserves_order_case_and_repetitions(self):
        src = (f'SOURCE CASE YES\nLAYOUT CASE YES\n{HEAD} RatioX "ratiox" m '
               f'{HEAD} OtherX\n{HEAD} RATIOX "M" OtherX')
        tree, _ = self.trees(src)
        self.check(src)
        rows = tree.statements[2:]
        self.assertEqual([[arg.source_text for arg in row.arguments] for row in rows],
                         [["RatioX", '"ratiox"', "m"], ["OtherX"], ["RATIOX", '"M"', "OtherX"]])

    def test_scope_and_trace_names(self):
        src = (f'#IFDEF BranchX\n{HEAD} FlavorX\n#ELSE\n{HEAD} "FlavorY"\n#ENDIF\n'
               f'DMACRO SetFactors ParamX {{\n{HEAD} ParamX\n}}\n{HEAD} FlavorX')
        self.trees(src)
        self.check(src)
        # A list without M does not rename the property used to trace the factor.
        trace = "TRACE PROPERTY BranchDev M M 0.125"
        for prefix in ("", HEAD + " RatioX ", HEAD + ' "RatioZ"\n'):
            with self.subTest(prefix=prefix):
                tree, _ = self.trees(prefix + trace)
                self.check(prefix + trace)
                prop = tree.statements[-1]
                self.assertIsInstance(prop, ast.TraceProperty)
                self.assertEqual(prop.source_text, trace)
                self.assertEqual([(field.kind, field.value.name) for field in prop.args[:2]],
                                 [("SOURCE", "M"), ("LAYOUT", "M")])

    def test_names_are_not_svrf_references_or_definitions(self):
        row = HEAD + ' GainKey "CountKey" MissingKey'
        self.check("LAYER GainKey 3\nVARIABLE CountKey 9\n" + row)
        self.check(row + "\nOutX = COPY MissingKey", "semantic.reference.undefined", "MissingKey")
        self.check(row + "\nVARIABLE LimitX GainKey", "semantic.reference.scalar_undefined", "GainKey")

    def test_command_suffix_collisions(self):
        for suffix in ("::Tail", ":07", " = COPY 1", " { COPY 2 }"):
            with self.subTest(suffix=suffix):
                src = HEAD + suffix
                hit = match_tokens(list(Lexer(src).tokens()), 0)
                self.assertTrue(hit is None or hit[0].name != HEAD)
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[0].keywords, HEAD.split()[:-1])
                if suffix.startswith(" "):
                    self.assertEqual(tree.statements[1].source_text, "NAME" + suffix)

    def test_adjacent_statements(self):
        row = HEAD + ' KeyOne "Key Two" Layer::KeyThree'
        for tail in ("Layer::Flag = COPY 1", '"Alpha Rule" { COPY 1 }', "LAYER KeepX 29",
                     "COPY 1", "AND 1 2", "1 AND 2", "KeyX AND COPY KeyY",
                     "LeftX NOT INTERACT RightY", "(LeftX OR RightY) AND ThirdZ",
                     "(LeftX) NOT AND RightY", "SOURCE PRIMARY ChipX", HEAD + " KeyFour",
                     "LVS SPICE IGNORE PARAMETER KeyOne", "TRACE PROPERTY DeviceX M M 0.3"):
            for gap in (" ", " // next\r\n "):
                with self.subTest(tail=tail, gap=gap):
                    tree, _ = self.trees(row + gap + tail)
                    first, second = tree.statements
                    self.assertEqual((first.source_text, second.source_text), (row, tail))
                    self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row+gap)))

    def test_missing_and_empty_names(self):
        for tail in ("", " // none\n", " LAYER KeepX 7", "\nKeepX = COPY 2",
                     " 1 AND 2", " NextCheck { COPY 1 }", "\n" + HEAD + " ScaleKey"):
            with self.subTest(tail=tail):
                src = HEAD + tail
                tree, _ = self.trees(src)
                first = tree.statements[0]
                self.assertEqual((first.source_text, first.arguments), (HEAD, []))
                for strict in (True, False):
                    self.check_diagnostics(src, [(MISSING, "error", 0, len(HEAD))], strict)
        for tail in ('""', "FirstX ''", 'AlphaX "" BetaX'):
            with self.subTest(tail=tail):
                src = HEAD + " " + tail
                self.trees(src)
                self.check(src, INVALID, '""' if '"' in tail else "''")
        src = HEAD + ' "" LblX ""'
        self.check_diagnostics(src, [(INVALID, "error", i, i+2) for i in (src.index('""'), src.rindex('""'))])

    def assert_recovery(self, bad, site, gap, tail):
        body = HEAD + " " + bad
        src = body + gap + tail
        start = body.rindex(site)
        self.check_diagnostics(src, [("validation.parse_error", "error", start, start+len(site))])
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, diagnostics = parse_with_diagnostics(src)
        warning, = diagnostics
        self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                         ("parser.parse_error", start, start+len(site)))
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body, tail))
        self.assertEqual((error.start_offset, error.end_offset), (0, len(body)))
        self.assertEqual((kept.start_offset, kept.end_offset), (len(body+gap), len(src)))
        if os.getenv("SVRF_NATIVE_EXE"):
            nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                             [("ErrorNode", (0, len(body))), (type(kept).__name__, (len(body+gap), len(src)))])

    def test_malformed_names_and_fields(self):
        for bad, site in (("12", "12"), ("KeyX 2.5", "2.5"), ("-7", "-"), ("5::Tail", "5"),
                          ("Alpha,Beta", ","), ("Alpha + Beta", "+"), ("KeyX *", "*"),
                          ("Tag?", "Tag?"), ("$ParamK", "$"), ("TagX (KindX)", "("),
                          ("(InnerX = COPY 1)", "("), ("TagX [ A = 2\n B = 4 ]", "["),
                          ("TagX::", "::"), ("Src::KeyX:", ":"), ('"open', '"open'),
                          ("TagX::'open", "'open"), (r'"escaped\"', r'"escaped\"')):
            with self.subTest(bad=bad):
                self.assert_recovery(bad, site, "\n", "KeepX = COPY 7")

    def test_recovery_at_boundaries(self):
        for bad, site in (("KeyX, MoreX", ","), ("KeyX::", "::")):
            for tail in ("LAYER KeepX 28", "KeepX = COPY 7", "KeepX { COPY 1 }",
                         "1 AND 2", HEAD + " LastX", "TRACE PROPERTY DeviceX M M 0.2"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, tail=tail, gap=gap):
                        self.assert_recovery(bad, site, gap, tail)
