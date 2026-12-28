"""Grammar and layer resolution for the two LVS DB specifications."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


PLAIN = "LVS DB LAYER"
CONNECTED = "LVS DB CONNECTIVITY LAYER"
HEADS = (PLAIN, CONNECTED)


class LvsDbTests(CrossParserChecks):
    def test_located_layer_list(self):
        for head in HEADS:
            with self.subTest(head=head):
                src = ('  ' + head.lower().replace(' ', '\n ') + '\n  MainA "Mixed Case"\n'
                       '  // another input\n  stack::Metal lib::"Top Face" "LAYER" mainA\nLAYER Next 8')
                tree, _ = self.trees(src)
                node, following = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, head.split())
                fields = [('MainA', ast.LayerRef('MAINA')), ('"Mixed Case"', ast.StringLiteral('Mixed Case')),
                          ('stack::Metal', ast.LayerRef('STACK::METAL')), ('lib::"Top Face"', ast.LayerRef('LIB::Top Face')),
                          ('"LAYER"', ast.StringLiteral('LAYER')),
                          ('mainA', ast.LayerRef('MAINA'))]
                for field, (raw, expected) in zip(node.arguments, fields, strict=True):
                    self.assertTrue(expected.structurally_equal(field))
                    start = src.index(raw)
                    self.assertEqual((field.start_offset, field.end_offset), (start, start + len(raw)))
                self.assertEqual((node.start_offset, node.end_offset), (2, src.index('\nLAYER Next')))
                self.assertEqual(following.name, 'NEXT')

    def test_statement_boundaries(self):
        for tail, kind in (('outputA = COPY X', ast.LayerAssignment), ('CHECK_A { COPY X }', ast.RuleCheckBlock),
                           ('X AND Y', ast.BinaryOp), ('"X" AND Y', ast.BinaryOp), ('COPY X', ast.UnaryOp),
                           ('#IFDEF Mode\nCOPY X\n#ENDIF', ast.IfDef), (PLAIN + ' Other', ast.Directive)):
            with self.subTest(tail=tail):
                tree, _ = self.trees(CONNECTED + ' routeA\nrouteB\n' + tail)
                node, following = tree.statements
                self.assertEqual([x.name for x in node.arguments], ['ROUTEA', 'ROUTEB'])
                self.assertIsInstance(following, kind)
        tree, _ = self.trees(PLAIN + ' X ' + CONNECTED + ' Y')
        self.assertEqual([n.keywords for n in tree.statements], [head.split() for head in HEADS])

    def test_named_inputs(self):
        prefix = ('LAYER Track 10\nLAYER "AND" 11\nCONNECT Track "AND"\n'
                  'overlapA = Track AND "AND"\n')
        for head in HEADS:
            with self.subTest(head=head):
                src = prefix + head + ' track\n "AND" overlapA'
                self.trees(src)
                self.check(src)
                self.check(head + ' Future\nLAYER Future 5')
                self.check(head + ' ""', 'semantic.lvs_db.name', '""')
                for name in ('UnknownA', '"Unknown layer"'):
                    self.check(prefix + head + ' Track ' + name, 'semantic.reference.undefined', name)
                self.check('VARIABLE NTracks 5\n' + head + ' NTracks', 'semantic.reference.undefined', 'NTracks')
                self.check('#IFDEF UseIt\nLAYER Shield 9\n#ENDIF\n' + head + ' Shield',
                           'semantic.reference.conditional', 'Shield', strict=False, severity='warning')

    def test_polygon_requirement_is_connectivity_only(self):
        for expr in ('ANGLE Base == 45', 'INTERNAL Base < 2'):
            with self.subTest(expr=expr):
                prefix = 'LAYER Base 10\nresultA = ' + expr + '\n'
                self.check(prefix + PLAIN + ' resultA')
                self.check(prefix + CONNECTED + ' Base "resultA"', 'semantic.lvs_db.polygon', '"resultA"')

    def check_recovery(self, prefix, site, tail):
        src = prefix + '\n' + tail
        self.check(src, 'validation.parse_error', site)
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ['parser.parse_error'])
        error, following = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual(following.name, 'NEXT')
        self.assertEqual(following.start_offset, len(prefix) + 1)
        if os.getenv('SVRF_NATIVE_EXE'):
            self.assertEqual(json.loads(self.native(src, '--ast')), tree.to_dict(False))

    def test_errors_retain_next_statement(self):
        for head in HEADS:
            self.check(head, 'validation.parse_error')
            for suffix, site in (('', 'LAYER'), (' 12', '12'), (' X 7', '7'), (' (X)', '('),
                                 (' X\n 123', '123'), (' Bad::', '::'), ('\n(X)', '('),
                                 (' X + Y', '+'), (' X, Y', ','), (' X [ Bad = 1\n Other = 2 ]', '[')):
                with self.subTest(head=head, suffix=suffix):
                    self.check_recovery(head + suffix, site, 'LAYER Next 8')

    def test_dangling_qualifier_before_definition(self):
        for tail in ('Next = COPY X', 'Next { COPY X }'):
            with self.subTest(tail=tail):
                self.check_recovery(CONNECTED + ' Bad::', '::', tail)
