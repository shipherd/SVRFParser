"""Named seed operands, statement boundaries and LVS selection diagnostics."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


SELECT = "LVS SELECT DEVICE BY SEED LAYER"
UNSELECT = "LVS UNSELECT DEVICE BY SEED LAYER"
HEADS = (SELECT, UNSELECT)


class LvsDeviceSelectionTests(CrossParserChecks):
    def test_located_seed_names(self):
        fields = [('SourceA', ast.LayerRef('SOURCEA')), ('"Seed One"', ast.StringLiteral('Seed One')),
                  ('lib::Top', ast.LayerRef('LIB::TOP')), ('copy::Unit', ast.LayerRef('COPY::UNIT')),
                  ('block::"Seed Two"', ast.LayerRef('BLOCK::Seed Two')),
                  ('"Tech A":low', ast.LayerRef('Tech A:LOW')), ('"LAYER"', ast.StringLiteral('LAYER'))]
        for head in HEADS:
            with self.subTest(head=head):
                row = (head.lower().replace(' ', '\n  ') + '\n  SourceA "Seed One"\n // another layer\n'
                       ' lib::Top copy::Unit block::"Seed Two" "Tech A":low "LAYER"')
                src = '  ' + row + '\nLAYER Next 5'
                tree, _ = self.trees(src)
                node, following = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, head.split())
                self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(row)))
                self.assertEqual(following.name, 'NEXT')
                for actual, (spelling, expected) in zip(node.arguments, fields, strict=True):
                    self.assertTrue(expected.structurally_equal(actual))
                    start = src.index(spelling)
                    self.assertEqual((actual.start_offset, actual.end_offset), (start, start + len(spelling)))

    def test_accumulation_and_overlap(self):
        src = ('LAYER BulkA 1\nLAYER "Seed One" 2\nStemA = COPY BulkA\n'
               'DEVICE Q StemA BulkA(p)\n'
               + SELECT + ' BulkA "Seed One" StemA BulkA ' + SELECT + ' StemA\n'
               + UNSELECT + ' BulkA StemA\n' + UNSELECT + ' BulkA')
        tree, _ = self.trees(src)
        device, *specs = tree.statements[3:]
        self.assertEqual(device.seed_layer, specs[0].arguments[2].name)
        self.assertEqual([s.keywords for s in specs], [h.split() for h in (SELECT, SELECT, UNSELECT, UNSELECT)])
        self.assertEqual([[a.source_text for a in s.arguments] for s in specs],
                         [['BulkA', '"Seed One"', 'StemA', 'BulkA'], ['StemA'], ['BulkA', 'StemA'], ['BulkA']])
        self.check(src)

    def test_following_statements(self):
        for head in HEADS:
            row = head + " SeedA\n SeedB"
            for tail in ("Next = COPY SeedA", '"Check A" { COPY SeedB }', "SeedA AND SeedB",
                         '"SeedA" AND SeedB', "COPY SeedA", "DEVICE Q SeedB SeedA(p)", "LAYER Next 9"):
                for gap in (" ", " // end\r\n"):
                    with self.subTest(head=head, gap=gap, tail=tail):
                        tree, _ = self.trees(row + gap + tail)
                        spec, following = tree.statements
                        self.assertEqual([a.name for a in spec.arguments], ["SEEDA", "SEEDB"])
                        self.assertEqual((spec.source_text, following.source_text), (row, tail))

    def test_layer_resolution(self):
        for head in HEADS:
            with self.subTest(head=head):
                self.check(head + ' lib::CoreA "Draw A"\nLAYER lib::CoreA 1\nLAYER "Draw A" 2')
                self.check('LAYER BaseA 7\n' + head + ' BaseA ""', 'semantic.directive.invalid_value', '""')
                for name in ('MissingA', '"Missing B"', 'lib::UnknownA'):
                    self.check(head + ' ' + name, 'semantic.reference.undefined', name)
                self.check('VARIABLE CountA 1\n' + head + ' CountA', 'semantic.reference.undefined', 'CountA')
                self.check('#IFDEF MODE\nLAYER CondA 4\n#ENDIF\n' + head + ' CondA',
                           'semantic.reference.conditional', 'CondA', strict=False, severity='warning')

    def check_recovery(self, bad, gap, tail, site):
        src = bad + gap + tail
        self.check(src, "validation.parse_error", site)
        tree, diagnostics = parse_with_diagnostics(src)
        warning, = diagnostics
        start = src.rindex(site)
        self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                         ("parser.parse_error", start, start + len(site)))
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            native = json.loads(self.native(src, "--ast", "--spans"))
            error, kept = native["statements"]
            self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
            self.assertEqual(offsets(kept), (len(bad + gap), len(src)))

    def test_missing_and_invalid_fields(self):
        for head in HEADS:
            self.check(head, "validation.parse_error")
            self.check_recovery(head, " ", UNSELECT + " SeedB", "LVS")
            for suffix, site in (("", "LAYER"), (" 17", "17"), (" SeedA\n 42", "42"),
                                 (" SeedA(ModelA)", "("), (" (SeedA)", "("), (" SeedA, SeedB", ","),
                                 (" SeedA + SeedB", "+"), (" SeedA [ P = 1\n Q = 2 ]", "[")):
                with self.subTest(head=head, suffix=suffix):
                    self.check_recovery(head + suffix, " ", "LAYER Next 8", site)
            for tail in ("Next = COPY X", "Next { COPY X }"):
                with self.subTest(head=head, tail=tail):
                    self.check_recovery(head, "\n", tail, "Next")
                    self.check_recovery(head + " Bad::", "\n", tail, "::")
                    self.check_recovery(head + " SeedA 12", " ", tail, "12")
