"""Named rule precision must reach database-grid checks."""

import os
from unittest.mock import patch

from tests.parser_checks import CrossParserChecks


class PrecisionGridScaleTests(CrossParserChecks):
    def check_scale_100(self, setup):
        # At 100 DBU per unit, BY is integral but STEP is half a DBU.
        # At the default precision both distances would be integral.
        src = setup + "out = SIZE 1 BY 0.01 INSIDE OF 2 STEP 0.005"
        self.check(src, "semantic.size.precision", "0.005")

    @patch.dict(os.environ, {"SVRF_TEST_SCALE": "100", "SVRF_TEST_DIVISOR": "2",
                             "SVRF_TEST_DIVIDEND": "200"})
    def test_direct_environment_inputs(self):
        for args in ("SVRF_TEST_SCALE", "$SVRF_TEST_SCALE", "${SVRF_TEST_SCALE}",
                     "SVRF_TEST_DIVISOR SVRF_TEST_DIVIDEND"):
            with self.subTest(args=args):
                self.check_scale_100(f"PRECISION {args}\n")

    def test_declared_scalars(self):
        for declarations, args in (
            ("VARIABLE factor 100\n", "factor"),
            ("VARIABLE baseVal 100\nVARIABLE factor baseVal\n", "factor"),
            ("VARIABLE baseVal 50\nVARIABLE factor baseVal * 2\n", "factor"),
            ("VARIABLE divisor 2\nVARIABLE dividend 200\n", "divisor dividend"),
            ("VARIABLE divisor 2\n", "divisor 200"),
            ("VARIABLE dividend 200\n", "2 dividend"),
        ):
            with self.subTest(declarations=declarations, args=args):
                self.check_scale_100(declarations + f"PRECISION {args}\n")

    @patch.dict(os.environ, {"SVRF_TEST_DIVIDEND": "10"})
    def test_mixed_inputs_preserve_fractional_ratio(self):
        src = ("VARIABLE divisor 4\nPRECISION divisor SVRF_TEST_DIVIDEND\n"
               "DFM ASSERT NUMBER [GRID] 0.4 0.2")
        self.check(src, "semantic.dfm_assert.number", "0.2")

    def test_conditional_scalar_consensus(self):
        for left, right in ((100, 100), (100, 2000), (2000, 100)):
            with self.subTest(left=left, right=right):
                setup = (f"#IFDEF MODE\nVARIABLE factor {left}\n"
                         f"#ELSE\nVARIABLE factor {right}\n#ENDIF\n"
                         "PRECISION factor\n")
                if left == right:
                    self.check_scale_100(setup)
                else:
                    # Only one branch is off-grid. Falling back to 1000 also fails.
                    self.check(setup + "out = SIZE 1 BY 0.0005")

    def test_named_precision_after_grid_use(self):
        src = "out = SIZE 1 BY 0.005\nVARIABLE factor 100\nPRECISION factor"
        self.check(src, "semantic.size.precision", "0.005")

    def test_variable_distance_consumers(self):
        setup = ("VARIABLE factor 100\nPRECISION factor\n"
                 "VARIABLE delta 0.5 / factor\n")
        for operation, code in (
            ("out = SIZE 1 BY delta", "semantic.size.precision"),
            ("out = DEANGLE 1 delta", "semantic.deangle.precision"),
            ("out = OFFGRID DIRECTIONAL 1 INSIDE OF LAYER 2 LEFT delta 0",
             "semantic.directional_grid.precision"),
            ("out = OFFGRID DIRECTIONAL 1 INSIDE OF LAYER 2 LEFT 1 delta",
             "semantic.directional_grid.precision"),
            ("DFM ASSERT NUMBER [GRID] delta", "semantic.dfm_assert.number"),
        ):
            with self.subTest(operation=operation):
                self.check(setup + operation, code, "delta")
