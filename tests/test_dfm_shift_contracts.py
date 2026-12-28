"""Boundary and numeric contracts for DFM SHIFT."""

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks


class ShiftContracts(CrossParserChecks):
    def test_signed_second_expression(self):
        for x, sep, y in (("1", " ", "+2*3"), ("1", " ", "+abs(2)"),
                          ("1", " ", "+Q::V"), ("1+2", " ", "+3"),
                          ("1-2", "\n", "+3*4"), ("1 + 2", " ", "3")):
            with self.subTest(x=x, sep=sep, y=y):
                src = "VARIABLE Q::V 3\nM = DFM SHIFT 1 BY " + x + sep + y
                tree, _ = self.trees(src)
                self.check(src)
                args = tree.statements[-1].expression.modifiers[0].arguments
                self.assertEqual([arg.source_text for arg in args], [x, y])

    def test_layer_precision_is_not_distance_precision(self):
        for layer in ("1.00000000000000001", "(1048575.00000000001)", "1e-400", "1e400"):
            with self.subTest(layer=layer):
                self.check("M = DFM SHIFT " + layer + " BY 0 0", "semantic.dfm_shift.layer_kind", layer)
        for layer in ("0", "10485750e-1", "1.000", "(1+2)"):
            self.check("PRECISION 100\nM = DFM SHIFT " + layer + " BY .00025 (-.00025)")

    def test_invalid_distances(self):
        for pair, site in (("1e400 0", "1e400"), ('"x" (1e300*1e300)', "(1e300*1e300)")):
            self.check("M = DFM SHIFT 1 BY " + pair, "semantic.directive.invalid_value", site)

    def test_name_boundaries(self):
        for tail, site in (('"" BY 1 2', '""'), ('Q::"" BY 1 2', '""'), ('1 BY 1 Q::""', '""'),
                           ("1 BY 1 2 Q::", "::"), ("1 BY 1 2 Q::V:", ":"),
                           ("1 BY 1 2 COPY::V", "COPY"), ('1 BY 1 "x"::V', "::")):
            with self.subTest(tail=tail):
                src = "M = DFM SHIFT " + tail + "\nK = 1"
                self.check(src, "validation.parse_error", site)
        for name in ("BY::V", "Q::V", "COPY::V"):
            src = "M = DFM SHIFT 1 BY 1 2 " + name + " = 1"
            tree, _ = self.trees(src)
            self.assertIsInstance(tree.statements[0].expression, ast.DRCOp)
            self.assertEqual(tree.statements[1].name, name)

    def test_wrapped_names_and_recovery(self):
        src = "LAYER Q::A 1\nVARIABLE Q::V 2\nM = DFM SHIFT Q::\nA BY 0 Q::\nV"
        self.trees(src)
        self.check(src)
        for field in ("Q::", "1 BY Q::", "1 BY 1 Q::", "1 BY 1 2 Q::"):
            broken = "M = DFM SHIFT " + field
            src = broken + "\nK = COPY B"
            end = len(broken)
            self.check_diagnostics(src, [
                ("semantic.error_node", "error", 0, end),
                ("parser.parse_error", "warning", end-2, end),
                ("semantic.reference.undefined", "warning", len(src)-1, len(src)),
            ], strict=False)
