"""Net selector keywords and ownership of adjacent layer operations."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class PexNetSelectorBoundaryTests(CrossParserChecks):
    def test_keyword_names_and_adjacent_selectors(self):
        rows = (
            'PEX EXTRACT INCLUDE LayoutNames Recursive Mask Ignore Distribute',
            'PEX EXTRACT EXCLUDE SourceNames TopLevel Recursive::Pin "TopLevel"',
            'PEX XACT LEFDEF Ignore LayoutNames Recursive Distribute::Pin',
            'PEX XACT LEFDEF Distribute Mask IgnoreX "Ignore"',
            'MASK SVDB DIRECTORY "Db"',
        )
        for gap in (" ", "\n"):
            src = gap.join(rows)
            tree, _ = self.trees(src)
            self.check(src)
            self.assertEqual([n.source_text for n in tree.statements], list(rows))
            self.assertEqual(tree.statements[0].arguments[2].name, "Mask")

    def test_prefix_and_postfix_operations(self):
        for row in ("PEX EXTRACT INCLUDE TopLevel Wire", "PEX EXTRACT EXCLUDE Mask",
                    'PEX XACT LEFDEF Distribute "Ignore"'):
            for tail in ("AND 1 2", "AND 1 > 1", "NOT INSIDE 1 2", "INSIDE EDGE 1 2",
                         "NOT RECTANGLE 1", "1 AND 2 CONNECTED", "1 AND > 1", "1 AREA < 2",
                         "1 COPY", "(1) COPY", "1 SIZE BY 2", "1 WITH WIDTH < 2", '1 NET "Tap"'):
                with self.subTest(row=row, tail=tail):
                    src = row + " " + tail
                    tree, _ = self.trees(src)
                    self.check(src)
                    self.assertEqual([n.source_text for n in tree.statements], [row, tail])

    def test_recovery_keeps_whole_next_statement(self):
        for row, tail, site in (
            ("PEX EXTRACT INCLUDE SOURCENAMES", "AND 1 2", "AND"),
            ("PEX XACT LEFDEF IGNORE", "1 AREA < 2", "1"),
            ("PEX EXTRACT EXCLUDE Wire TOPLEVEL", "AND 1 2", "TOPLEVEL"),
            ("PEX XACT LEFDEF DISTRIBUTE Bad?", "1 COPY", "Bad?"),
            ("PEX EXTRACT INCLUDE Wire (Inner = COPY 1)", "PEX EXTRACT EXCLUDE NextWire", "("),
        ):
            for gap in (" ", "\n"):
                with self.subTest(row=row, gap=gap):
                    src = row + gap + tail
                    self.check(src, "validation.parse_error", site)
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, tail))
