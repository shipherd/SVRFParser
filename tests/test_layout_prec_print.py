"""Round-trip layout precision without turning operands into options or files."""
import os
import unittest

from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


DATABASES = (
    ("PATH", ""),
    ("PATH2", '\nLAYOUT PRIMARY2 "C"\nLAYOUT SYSTEM2 OASIS'),
)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class LayoutPrecisionPrint(CrossParserChecks):
    def test_precision_operands(self):
        for head, companions in DATABASES:
            for operands in ("2.5", "4 3", "(MAG)", "(MAG) 3", "4 (DEN)", "(MAG) (DEN)", "4 (ABS(DEN))"):
                with self.subTest(head=head, operands=operands):
                    src = ('VARIABLE MAG 3\nVARIABLE DEN 2\n'
                           f'LAYOUT {head} "A" PREC {operands} GOLDEN "B" MAG DEN{companions}')
                    tree, _ = self.trees(src)
                    self.assertEqual(SvrfPrinter().emit(tree), src)
                    self.check_diagnostics(src, [], strict=True)

    def test_invalid_precision_after_reparse(self):
        for head, companions in DATABASES:
            for operands, site in (("(MAG)", "(MAG)"), ("(MAG) 3", "(MAG)"), ("4 (DEN)", "(DEN)")):
                with self.subTest(head=head, operands=operands):
                    src = ('VARIABLE MAG 0\nVARIABLE DEN 0\n'
                           f'LAYOUT {head} "A" PREC {operands}{companions}')
                    tree, _ = self.trees(src)
                    for text in (src, SvrfPrinter().emit(tree)):
                        start = text.index(site)
                        self.check_diagnostics(text, [
                            ("semantic.directive.invalid_value", "error", start, start + len(site))
                        ], strict=True)
