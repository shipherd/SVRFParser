"""SPICE insertion payloads, literal names and statement boundaries."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


HEAD = "LVS SPICE INSERT"
SOURCE = HEAD + " SOURCE TEXT"
LAYOUT = HEAD + " LAYOUT TEXT"
BLOCK = "[/*Rtrim ViaP ViaN 760*/]"
SYNTAX = "validation.parse_error"
INVALID = "semantic.directive.invalid_value"
DUPLICATE = "semantic.lvs_spice.duplicate_insert"


class LvsInsertTextTests(CrossParserChecks):
    def test_multiline_verbatim_block_and_qualified_cell(self):
        block = "[/*\n  * MixedCase [a] ] @ } // | &\n  .param Vref='Gain*2'\n*/]"
        for side in ("Layout", "Source"):
            with self.subTest(side=side):
                option = side + "\nTeXt\n" + block
                sub = "SubCircuit\nSource::TileA:Out"
                src = "lvs\nspice insert\n" + option + "\n" + sub
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, HEAD.split())
                self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
                text, target = node.arguments
                self.assertIsInstance(text, ast.GeometryOption)
                self.assertEqual((text.kind, text.source_text), (side.upper() + " TEXT", option))
                body, = text.arguments
                self.assertIsInstance(body, ast.OperationClause)
                self.assertEqual((body.text, body.source_text), (block, block))
                self.assertEqual((target.kind, target.source_text), ("SUBCIRCUIT", sub))
                cell, = target.arguments
                self.assertIsInstance(cell, ast.TraceName)
                self.assertEqual(cell.name, "Source::TileA:Out")
                self.assertEqual(cell.source_text, cell.name)
                self.assertIn(block, SvrfPrinter().emit(tree))

    def test_global_and_literal_subcircuits(self):
        for suffix, name in (("", None), (' SUBCIRCUIT "Amp A"', "Amp A"),
                             (" SUBCIRCUIT Subcircuit::Mix", "Subcircuit::Mix"),
                             (" SUBCIRCUIT Lib::\nChild", "Lib::Child")):
            with self.subTest(suffix=suffix):
                src = SOURCE + " [ \n /*.param Offset=5*/\n ]" + suffix
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(len(node.arguments), 1 + bool(suffix))
                if name:
                    cell, = node.arguments[1].arguments
                    if '"' in suffix:
                        self.assertIsInstance(cell, ast.StringLiteral)
                        self.assertEqual(cell.value, name)
                    else:
                        self.assertEqual(cell.name, name)

    def test_following_statement(self):
        for suffix in ("", " SUBCIRCUIT MiXeD"):
            statement = LAYOUT + " " + BLOCK + suffix
            for following in ("SUBCIRCUIT = COPY Base", "Layout::Next = COPY Base", "TEXT { COPY Base }",
                              "Base AND Base", "SOURCE PRIMARY Chip", SOURCE + " " + BLOCK):
                with self.subTest(suffix=suffix, following=following):
                    src = "LAYER Base 9\n" + statement + " " + following
                    self.check(src)
                    tree, _ = self.trees(src)
                    node, kept = tree.statements[-2:]
                    self.assertEqual((node.source_text, kept.source_text), (statement, following))

    def test_required_fields(self):
        for src in (HEAD, HEAD + " SOURCE", LAYOUT, SOURCE + " " + BLOCK + " SUBCIRCUIT"):
            with self.subTest(src=src):
                self.check(src, SYNTAX, "")
        for src, site in ((LAYOUT + " [/* \n */]", "[/* \n */]"),
                          (SOURCE + " " + BLOCK + ' SUBCIRCUIT ""', '""')):
            self.trees(src)
            self.check(src, INVALID, site)

    def assert_recovery(self, bad, site, gap, following):
        src = bad + gap + following
        self.check(src, SYNTAX, site)
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual(kept.source_text, following)
        self.assertEqual(kept.start_offset, len(bad + gap))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_incomplete_statement_preserves_next(self):
        for bad in (HEAD, HEAD + " LAYOUT", SOURCE, SOURCE + " " + BLOCK + " SUBCIRCUIT"):
            for gap, following in ((" ", "Keep::Me = COPY Base"), ("\n", "SUBCIRCUIT { COPY Base }"),
                                   (" ", "LAYOUT PRIMARY Chip"), ("\n", "Base AND Other")):
                with self.subTest(bad=bad, following=following):
                    site = following.split("::")[0].split()[0]
                    self.assert_recovery(bad, site, gap, following)

    def test_malformed_fields_recover(self):
        statement = SOURCE + " " + BLOCK
        for bad, site in (
            (HEAD + " BOTH TEXT " + BLOCK, "BOTH"),
            (HEAD + " LAYOUT " + BLOCK, "["),
            (HEAD + " TEXT " + BLOCK, "TEXT"),
            (SOURCE + ' "plain"', '"plain"'),
            (SOURCE + " []", "["),
            (SOURCE + " [ Bad = COPY Base ]", "["),
            (LAYOUT + " [/*a*/ /*b*/]", "["),
            (LAYOUT + " [/*open*/", "["),
            (statement + "\n" + BLOCK, "["),
            (statement + "\nSUBCIRCUIT A\nSUBCIRCUIT B", "SUBCIRCUIT"),
            (statement + " SUBCIRCUIT Mixed extra", "extra"),
            (statement + " SUBCIRCUIT Mixed::", "::"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(bad=bad, gap=gap):
                    self.assert_recovery(bad, site, gap, "Kept = COPY Base")

    def test_duplicate_scope_and_case(self):
        layout = LAYOUT + " " + BLOCK
        source = SOURCE + " " + BLOCK
        a = source + " SUBCIRCUIT TileA"
        b = source + ' SUBCIRCUIT "tilea"'
        self.check("\n".join((layout, source, a, layout + " SUBCIRCUIT TileA")))
        self.check(layout + "\n" + layout, DUPLICATE, layout)
        self.check(a + "\n" + b, DUPLICATE, b)
        self.check(a + "\n" + b + "\nSOURCE CASE YES")
        self.check(a + "\n" + a + "\nSOURCE CASE YES", DUPLICATE, a)

    def test_conditional_insertions(self):
        src = LAYOUT + " " + BLOCK
        self.check("#IFDEF Mode\n" + src + "\n#ELSE\n" + src + "\n#ENDIF")
        possible = "#IFDEF Mode\n" + src + "\n#ENDIF\n" + src
        self.check(possible, DUPLICATE, src, strict=False, severity="warning")
        self.check(possible, DUPLICATE, src)
