"""Boundary, literal and recovery checks for SPICE insertions."""

import json
import os

from svrf_parser import ast, lvs_insert_text, parse_with_diagnostics, typed_directives
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks


HEAD = "LVS SPICE INSERT"
INSERT = HEAD + " SOURCE TEXT [/*x*/]"
TARGET = INSERT + " SUBCIRCUIT "


class SpiceInsertEdges(CrossParserChecks):
    def test_following_operations(self):
        for row in (INSERT, TARGET + "q::Text", TARGET + '"007"'):
            for tail in ("(1 OR 2) AND 3", "(1) NOT AND 2", "1 AREA > 0", "(1) LENGTH > 0",
                         "AND 1 2", "NOT AREA 1 > 0", "1 NOT INTERACT 2", "NOT INTERACT 1 2",
                         "SUBCIRCUIT AREA > 0", "1 ANGLE >= 7", "1 VERTEX > 3", "1 SIZE BY 1",
                         '1 NET "q"', "1 COPY", "1 WITH WIDTH > 0", "1 AND > 1", "AND 1 > 2"):
                for gap in (" ", " // next\r\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (row, tail))
                        self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row + gap)))

    def test_literal_context_and_comments(self):
        block = "[ \n/* ] @ ' // { #IFDEF [ */\n]"
        prefix = HEAD + " /* gap */ LAYOUT // side\nTEXT" + block + "/* gap */SUBCIRCUIT "
        for raw, name in (('"SUBCIRCUIT"', "SUBCIRCUIT"), ("'a/*b*/c'", "a/*b*/c"),
                          ('"q?"', "q?"),
                          ('Source /* gap */ :: "a b":02', 'Source::"a b":02'),
                          ("q /* gap */ :: /* gap */ COPY", "q::COPY")):
            with self.subTest(raw=raw):
                src = prefix + raw + " // end\nCOPY 1"
                self.check(src)
                tree, _ = self.trees(src)
                node, kept = tree.statements
                self.assertEqual((node.source_text, kept.source_text), (prefix + raw, "COPY 1"))
                body, cell = (arg.arguments[0] for arg in node.arguments)
                self.assertEqual((body.text, cell.source_text), (block, raw))
                self.assertEqual(cell.value if isinstance(cell, ast.StringLiteral) else cell.name, name)
                contexts = annotate_expression_contexts(tree)
                self.assertEqual(contexts.semantic_context_for(cell), "literal")
                roles = typed_directives.argument_roles(lvs_insert_text, tuple(node.keywords), node)
                self.assertEqual(list(roles), [("literal", body), ("literal", cell)])

    def test_quoted_components_use_literal_identity(self):
        for raw, quoted in (('q /* gap */ :: "a b":02', '"q::a b:02"'),
                            (r'"a\"b":q', r'"a\"b:q"'), ("q::'COPY'", '"q::copy"')):
            with self.subTest(raw=raw):
                first, second = TARGET + raw, TARGET + quoted
                self.check(first + "\n" + second, "semantic.lvs_spice.duplicate_insert", second)
        self.check(TARGET + "q::'COPY'\n" + TARGET + '"q::copy"\nSOURCE CASE YES')
        self.check(TARGET + "q::'COPY'\n" + TARGET + "\"q::'COPY'\"")

    def test_comment_is_not_a_qualifier(self):
        row = TARGET + "q"
        for comment in ("@ :", "@ ::"):
            with self.subTest(comment=comment):
                tree, _ = self.trees(row + "\n" + comment + "\nCOPY 3")
                node, kept = tree.statements
                self.assertEqual((node.source_text, kept.source_text), (row, "COPY 3"))

    def assert_recovery(self, bad, gap, tail, site):
        src = bad + gap + tail
        self.check(src, "validation.parse_error", site)
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
        self.assertEqual(kept.start_offset, len(bad + gap))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_missing_name_leaves_operation(self):
        for tail, site in (("(1 OR 2) AND 3", "("), ("1 AREA > 0", "1"), ("1 AND 2", "1"),
                           ("1 NOT INTERACT 2", "1")):
            with self.subTest(tail=tail):
                self.assert_recovery(TARGET.rstrip(), " ", tail, site)

    def test_incomplete_head_leaves_text_command(self):
        for row, tail, site in ((HEAD, 'LAYOUT TEXT "z" 1 2 3', "LAYOUT"),
                                (HEAD + " SOURCE", "TEXT 1 2", "TEXT"),
                                (HEAD + " SOURCE", "TEXT DEPTH ALL", "TEXT"),
                                (HEAD + " LAYOUT", "TEXT LAYER 1", "TEXT")):
            for gap in (" ", " // next\n"):
                with self.subTest(row=row, tail=tail, gap=gap):
                    self.assert_recovery(row, gap, tail, site)

    def test_invalid_literals(self):
        for raw, site in (("017", "017"), ("1.25", "1.25"), ("q?", "q?"), ("p::q?", "q?"),
                          ('"unfinished', '"unfinished'),
                          ("q::'unfinished", "'unfinished"), (r'"escaped\"', r'"escaped\"')):
            with self.subTest(raw=raw):
                self.assert_recovery(TARGET + raw, "\n", "COPY 3", site)

    def test_recovery_skips_embedded_heads(self):
        for suffix, site in (("q::COPY", "q"), ("q:LAYOUT", "q"), ("(z = COPY 1)", "("),
                             ("q::TEXT [/*x*/]", "q")):
            for tail in ("LAYER z 9", "COPY 3", "r::z = COPY 3"):
                with self.subTest(suffix=suffix, tail=tail):
                    self.assert_recovery(INSERT + " " + suffix, " ", tail, site)

    def test_incomplete_qualifier_leaves_definition(self):
        for row, site in ((TARGET + "q::COPY::", "::"), (INSERT + " q::COPY::", "q")):
            for gap in (" ", " /* gap */\n"):
                with self.subTest(row=row, gap=gap):
                    self.assert_recovery(row, gap, "r:z = COPY 3", site)
