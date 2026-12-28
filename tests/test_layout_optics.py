"""Located optical layer lists, name resolution and field boundaries."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


HEADS = ("LAYOUT PHOTONICS LAYER", "LAYOUT GRATING LAYER")
ORIGINAL = "semantic.layout_optics.original_layer"


class LayoutOpticsTests(CrossParserChecks):
    def test_ordered_names_and_quoted_patterns(self):
        fields = [
            ("GuideA", ast.LayerRef("GUIDEA")),
            ('"Core Light"', ast.StringLiteral("Core Light")),
            ("stack::MaskA", ast.LayerRef("STACK::MASKA")),
            ('lib::"Top Face"', ast.LayerRef("LIB::Top Face")),
            ("DRC:guide", ast.LayerRef("DRC:GUIDE")),
            ('"LAYER"', ast.StringLiteral("LAYER")),
            ('"In*Side*"', ast.StringLiteral("In*Side*")),
            ('"*"', ast.StringLiteral("*")),
            ("guideA", ast.LayerRef("GUIDEA")),
        ]
        for head in HEADS:
            with self.subTest(head=head):
                src = "  " + head.lower().replace(" ", "\n ") + "\n  "
                src += " ".join(raw for raw, _ in fields[:2]) + " // continuation\n  "
                src += " ".join(raw for raw, _ in fields[2:])
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, head.split())
                self.assertEqual((node.start_offset, node.end_offset), (2, len(src)))
                for field, (raw, expected) in zip(node.arguments, fields, strict=True):
                    self.assertTrue(expected.structurally_equal(field))
                    at = src.index(raw)
                    self.assertEqual((field.start_offset, field.end_offset), (at, at + len(raw)))

    def test_repeated_directives_and_forward_references(self):
        src = (f'{HEADS[0]} GuideA GuideA {HEADS[0]} "GuideA" "Port*End*"\n'
               f'{HEADS[1]}\n  stack::Ring "Core Layer"\n{HEADS[1]} "*"\n'
               'LAYER GuideA 31\nLAYER stack::Ring 32\nLAYER "Core Layer" 33')
        tree, _ = self.trees(src)
        self.check(src)
        self.assertEqual([(n.keywords, len(n.arguments)) for n in tree.statements[:4]],
                         [(HEADS[0].split(), 2), (HEADS[0].split(), 2),
                          (HEADS[1].split(), 2), (HEADS[1].split(), 1)])

    def test_only_original_names_resolve(self):
        prefix = 'LAYER BaseA 4\nDerivedA = COPY BaseA\nVARIABLE WeightA 9\n'
        for head in HEADS:
            for name, code in (('""', "semantic.directive.invalid_value"),
                               ("DerivedA", ORIGINAL), ('"DerivedA"', ORIGINAL),
                               ("WeightA", "semantic.reference.undefined"),
                               ("AbsentA", "semantic.reference.undefined"),
                               ('"Absent A"', "semantic.reference.undefined"),
                               ("lib::Absent", "semantic.reference.undefined")):
                with self.subTest(head=head, name=name):
                    src = prefix + head + ' BaseA "Derived*"\n ' + name
                    self.trees(src)
                    self.check(src, code, name)

    def test_branch_specific_origin(self):
        for head in HEADS:
            with self.subTest(head=head):
                prefix = "#IFDEF USE_INPUT\nLAYER MaskA 42\n"
                self.check(prefix + "#ENDIF\n" + head + " MaskA",
                           "semantic.reference.conditional", "MaskA", strict=False, severity="warning")
                self.check(prefix + "#ELSE\nMaskA = COPY 1\n#ENDIF\n" + head + " MaskA",
                           ORIGINAL, "MaskA", strict=False, severity="warning")

    def test_missing_names(self):
        for head in HEADS:
            for tail in ("", " NextA = COPY 1", "\nRuleA { COPY 1 }", " LAYER NextA 9", "\n1 AND 2"):
                with self.subTest(head=head, tail=tail):
                    src = head + tail
                    tree, _ = self.trees(src)
                    self.assertEqual(tree.statements[0].arguments, [])
                    self.assertEqual(len(tree.statements), 2 if tail else 1)
                    self.check(src, "semantic.directive.missing_argument", head)

    def test_statement_boundaries(self):
        for head in HEADS:
            command = head + '\n  "Wire*"'
            for tail in (" NextA = COPY 1", ' "RuleA" { COPY 1 }', "\nLAYER NextA 9",
                         " LAYOUT PRIMARY ChipA", "\nCOPY 1", " 1 AND 2", "\n(1 AND 2) OR 3",
                         "\n#IFDEF USE_A\nCOPY 1\n#ENDIF"):
                with self.subTest(head=head, tail=tail):
                    src = command + tail
                    tree, _ = self.trees(src)
                    node, following = tree.statements
                    self.assertEqual((node.source_text, following.source_text), (command, tail.strip()))
                    self.check(src)

    def test_malformed_fields_recover_at_the_next_statement(self):
        for head in HEADS:
            for fields, site in (("12", "12"), ("WireA\n 7", "7"), ("-1", "-"),
                                 ("WireA*", "*"), ("*WireA", "*"), ("WireA *", "*"),
                                 ("WireA, WireB", ","), ("(WireA)", "("), ("WireA + WireB", "+"),
                                 ("WireA [ PinA = 1\n PinB = 2 ]", "["), ("lib::", "::")):
                for gap, tail in (("\n", "NextA = COPY 1"), ("\n", "RuleA { COPY 1 }"),
                                  (" ", "LAYOUT PRIMARY ChipA")):
                    if fields == "lib::" and gap == " ":
                        continue
                    with self.subTest(head=head, fields=fields, tail=tail):
                        command = head + " " + fields
                        src = command + gap + tail
                        with self.assertRaises(ParseError):
                            parse(src, strict=True)
                        self.check(src, "validation.parse_error", site)
                        tree, ds = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                        error, following = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, following.source_text), (command, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_unterminated_quoted_pattern(self):
        for head in HEADS:
            self.check(head + ' "Open*', "validation.parse_error", '"Open*')
