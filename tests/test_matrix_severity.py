"""Conditional MATRIX diagnostics must reflect complete configurations."""

from itertools import product

from svrf_parser import parse
from svrf_parser.lvs_matrix import matrix_severity
from svrf_parser.preprocessor_guards import GuardIndex, configuration_rows
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_lvs_short_equivalent import HEAD, MATRIX_CONTROLS, PREFIX


USE = HEAD + " MATRIX"
CONFLICT = "LVS REDUCE SERIES MOS YES"
CODE = PREFIX + "matrix"


class MatrixSeverityTests(CrossParserChecks):
    def test_joint_truth_table(self):
        inner = f"#IFDEF G\n{USE}\n#ELSE\n{USE}\n#ENDIF"
        rows = parse(f"#IFDEF F\n{inner}\n#ELSE\n{inner}\n#ENDIF", strict=True).statements
        guards = GuardIndex(rows)
        leaves = [region for _, region, _ in configuration_rows(rows, guards)]
        self.assertEqual(len(leaves), 4)
        # One bit per leaf. Compare guard reasoning with direct set intersection.
        paths = [{r for i, r in enumerate(leaves) if mask & (1 << i)} for mask in range(16)]
        selectors = (0b0011, 0b0101, 0b0110, 0b0001)
        choices = [(mask, mask ^ 15, 15) for mask in selectors]
        for a, b, c, d, blocked in product(*choices, range(16)):
            valid = a & b & c & d & ~blocked
            controls = [paths[m] for m in (a, b, c, d, blocked)]
            want = 0 if valid == 15 else 1 if valid else 2
            self.assertEqual(matrix_severity(controls, range(4), 4, guards.root), want, (a, b, c, d, blocked))

    def test_complementary_settings(self):
        # Each prerequisite is present on the first arm, the second, or both.
        for strict in (False, True):
            cases = []
            for masks in product((1, 2, 3), repeat=len(MATRIX_CONTROLS)):
                arms = ["\n".join(row for row, mask in zip(MATRIX_CONTROLS, masks) if mask & side)
                        for side in (1, 2)]
                src = f"#IFDEF F\n{arms[0]}\n#ELSE\n{arms[1]}\n#ENDIF\n{USE}"
                valid = sum(all(mask & side for mask in masks) for side in (1, 2))
                severity = "error" if strict or not valid else "warning"
                want = [] if valid == 2 else [(CODE, severity, src.index("MATRIX"), len(src))]
                cases.append((src, want))
            with self.subTest(strict=strict):
                check_matrix(self, cases, strict=strict)

    def test_conflict_blocks_only_complete_arm(self):
        setup = "\n".join(MATRIX_CONTROLS)
        src = f"{USE}\n#IFDEF F\n{setup}\n{CONFLICT}\n#ENDIF"
        self.check(src, CODE, "MATRIX", strict=False)
        other = f"{USE}\n#IFDEF F\n{setup}\n#ELSE\n{CONFLICT}\n#ENDIF"
        self.check(other, CODE, "MATRIX", strict=False, severity="warning")
        self.check(other, CODE, "MATRIX")

    def test_pairwise_overlap_is_not_joint_coverage(self):
        a, b, c, d = MATRIX_CONTROLS
        src = (f"{d}\n#IFDEF F\n{a}\n{b}\n#ELSE\n{c}\n"
               f"#IFDEF G\n{a}\n#ELSE\n{b}\n#ENDIF\n#ENDIF\n{USE}")
        self.check(src, CODE, "MATRIX", strict=False)

    def test_guarded_use(self):
        a, b, c, d = MATRIX_CONTROLS
        setup = f"{c}\n{d}\n#IFDEF F\n{a}\n#ENDIF\n#IFDEF G\n{b}\n#ENDIF"
        self.check(f"{setup}\n{USE}", CODE, "MATRIX", strict=False, severity="warning")
        self.check(f"{setup}\n#IFDEF F\n#IFDEF G\n{USE}\n#ENDIF\n#ENDIF", strict=False)
        blocked = f"{setup}\n#IFDEF F\n#IFDEF G\n{CONFLICT}\n#ENDIF\n#ENDIF"
        self.check(f"{blocked}\n{USE}", CODE, "MATRIX", strict=False)

    def test_complete_settings_outside_use(self):
        a, b, c, d = MATRIX_CONTROLS
        setup = (f"{c}\n{d}\n#IFDEF F\n#IFDEF G\n{a}\n#ELSE\n{b}\n#ENDIF\n"
                 f"#ELSE\n{a}\n{b}\n#ENDIF")
        self.check(f"{setup}\n{USE}", CODE, "MATRIX", strict=False, severity="warning")
        self.check(f"{setup}\n#IFNDEF F\n{USE}\n#ENDIF", strict=False)
        self.check(f"{setup}\n#IFDEF F\n{USE}\n#ENDIF", CODE, "MATRIX", strict=False)
