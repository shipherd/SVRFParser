import unittest
from itertools import product

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


HEAD = "PEX XACT CONTROL"
OPEN = "[ EXTRACT_CONTROL { NET: A MODEL: RC"
BODY = OPEN + " } ]"


class PexControlBoundaryTests(unittest.TestCase):
    def test_control_sources_keep_their_own_words(self):
        targets = ('[ NETLIST_CONTROL { MODEL: RC NETLIST: Out NETLIST_FORMAT: SPEF'
                   ' NET: "A[0]" MODEL: Cg NETLIST: Second NETLIST_FORMAT: DSPF } ]')
        for source in ("FILE LAYER.ctl", 'FILE "LAYER"', "FILE Run", targets,
                       "[ EXTRACT_CONTROL { NET:\n LAYER PEX\n MODEL: R } ]"):
            with self.subTest(source=source):
                row = HEAD + " " + source
                tree = parse(row + " AND 1 2", strict=True)
                self.assertEqual([n.source_text for n in tree.statements], [row, "AND 1 2"])
                self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def check_recovery(self, row, gap, tail):
        src = row + gap + tail
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail))

    def test_missing_source_or_delimiter(self):
        tails = ("LAYER M 1", "PEX TEMPERATURE 10", '"Q" { COPY M }', "1 = COPY M",
                 "EXTRACT_CONTROL = COPY 1", "AND 1 2", "1 AND 2")
        for suffix, gap, tail in product(("", " FILE", " " + OPEN, " " + OPEN + " }"), (" ", "\n"), tails):
            with self.subTest(suffix=suffix, gap=gap, tail=tail):
                self.check_recovery(HEAD + suffix, gap, tail)

    def test_invalid_sources_are_one_error(self):
        for source in ("FILE A " + BODY, BODY + " " + BODY, BODY + " FILE A",
                       "FILE A Extra", BODY + " Extra", 'FILE "Open',
                       '[ EXTRACT_CONTROL { NET: "Open\n MODEL: RC } ]'):
            with self.subTest(source=source):
                self.check_recovery(HEAD + " " + source, "\n", "Next { COPY M }")
