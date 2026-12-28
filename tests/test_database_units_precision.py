"""Precision ratios require exact integers; a single scale can be real."""

import os
from unittest.mock import patch

from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks, check_matrix


HEADS = ("PRECISION", "LAYOUT PRECISION", "DRC RESULTS DATABASE PRECISION")
FRACTION = "1.00000000000000001"
INVALID = "semantic.directive.invalid_value"


def case(row, code=None, *, before="", after="\nLAYER Kept 3"):
    start = len(before)
    return before + row + after, [(code, "error", start, start + len(row))] if code else []


class DatabaseUnitsPrecision(CrossParserChecks):
    def test_exact_ratio_fields(self):
        cases = []
        for head in HEADS:
            for pair in ("{} 3", "3 {}"):
                for value in (FRACTION, "0.99999999999999999999", "+100000000000000001e-17",
                              "9007199254740992.5", "0", "-2", "1.5"):
                    cases.append(case(head + " " + pair.format(value), INVALID))
                for value in ("+2", "3.0", "30e-1", "1.25e2", "9007199254740993.0"):
                    cases.append(case(head + " " + pair.format(value)))
        check_matrix(self, cases, strict=True)

    def test_round_trip_preserves_fraction_and_sites(self):
        first, second = "+\n(2)", "(+ /* sign */\n" + FRACTION + ")"
        row = "PRECISION " + first + " " + second
        tree, _ = self.trees(row + "\nLAYER Kept 3")
        directive, following = tree.statements
        self.assertEqual(directive.arguments, [2, 1.0])
        self.assertEqual([directive.argument_site(i).source_text for i in range(2)], [first, second])
        self.assertEqual(following.name, "KEPT")
        emitted = SvrfPrinter().emit(directive)
        check_matrix(self, [case(row, INVALID), case(emitted, INVALID)], strict=True)

    def test_range_and_single_real(self):
        cases = []
        for head in HEADS:
            for value in ("0.125", FRACTION, "+1.75e-3", "1e-300"):
                cases.append(case(head + " " + value))
            for value in ("1e310", "+1e-400", "9" * 5000):
                for fields in (value, value + " 2", "2 " + value):
                    cases.append(case(head + " " + fields, INVALID, after="\n" + head + " 2"))
        check_matrix(self, cases, strict=True)

    def test_groups_and_split_signs(self):
        cases = []
        for head in HEADS:
            for wrap in ("({})", "+ /* sign */\n{}", "(+\n{})", "+\n({})"):
                for pair in ("{} 3", "3\n{}"):
                    for value, code in (("10e-1", None), (FRACTION, INVALID), ("1e310", INVALID)):
                        row = head + " " + pair.format(wrap.format(value))
                        cases.append(case(row, code, after=" " + head + " 2" if code else "\nLAYER Kept 3"))
                cases.append(case(head + " " + wrap.format("0.375")))
            cases.append(case(head + " 2 -\n(3)", INVALID))
        check_matrix(self, cases, strict=True)

    @patch.dict(os.environ, {"SVRF_TEST_RATIO_FIELD": "+" + FRACTION})
    def test_named_values(self):
        cases = [
            case("PRECISION $SVRF_TEST_RATIO_FIELD"),
            case("PRECISION 2 ${SVRF_TEST_RATIO_FIELD}", INVALID),
            case("LAYOUT PRECISION $PRECISION_D $PRECISION_N"),
            case("DRC RESULTS DATABASE PRECISION $PRECISION_N " + FRACTION, INVALID),
        ]
        for head in HEADS:
            for declaration, fields, code in (
                ("ENVIRONMENT", "Factor 2", None),
                ("ENVIRONMENT", FRACTION + " Factor", INVALID),
                ("1.5", "Factor", None),
                ("1.5", "2 Factor", INVALID),
                ("6 / 2", "2 Factor", None),
            ):
                cases.append(case(head + " " + fields, code, before="VARIABLE Factor " + declaration + "\n"))
        check_matrix(self, cases, strict=True)

    def test_grid_and_setting_ownership(self):
        probe = "Y = SIZE 1 BY "
        off = "semantic.size.precision"
        cases = [
            case("0.0005", off, before=probe),
            case("0.0005", off, before="LAYOUT PRECISION 2000\nDRC RESULTS DATABASE PRECISION 2000\n" + probe),
            case("0.0005", before="PRECISION 2 4000\n" + probe),
            case("0.0005", before="VARIABLE Factor ENVIRONMENT\nPRECISION 2 Factor\n" + probe),
            case("PRECISION 2 " + FRACTION, INVALID, after="\n" + probe + "0.0005"),
        ]
        for head in HEADS:
            bad, valid = head + " " + FRACTION + " 2", head + " 0.25"
            cases.append(case(bad, INVALID, after="\n" + valid))
            cases.append(case(bad, INVALID, before=valid + "\n"))
            cases.append(case(head + " 1 2 3", "semantic.directive.argument_shape", after="\n" + valid))
        check_matrix(self, cases, strict=True)

    def test_valid_scale_still_governs_grid(self):
        cases = []
        probe = "Y = SIZE 1 BY 0.0025"
        valid = "PRECISION 200"
        for bad in ("PRECISION " + FRACTION + " 2", "PRECISION 2 1e310"):
            for rows in ((bad, valid, probe), (probe, valid, bad)):
                src = "\n".join(rows)
                start = src.index(bad)
                offset = src.index("0.0025")
                cases.append((src, [
                    (INVALID, "error", start, start + len(bad)),
                    ("semantic.size.precision", "error", offset, offset + len("0.0025")),
                ]))
            cases.append(case(bad, INVALID, after="\n#IFDEF Alt\nPRECISION 1000\n#ENDIF\n" + probe))
        check_matrix(self, cases, strict=True)

    def test_split_sign_before_operation(self):
        cases = []
        for head in HEADS:
            for operation in ("1 AND 2", "(1) AND 2"):
                for sign in ("+", "-"):
                    cases.append(case(head + " 2 " + sign, INVALID, after="\n" + operation))
        check_matrix(self, cases, strict=True)

    def test_unclosed_group_keeps_following_statement(self):
        cases = []
        for head in HEADS:
            for partial in ("(", "(+ 2", "2 +\n(", "2 ( + 3"):
                broken = head + " " + partial
                for gap in (" ", "\n", "\n1 AND 2\n", "\n(1) AND 2\n"):
                    src = broken + gap + "PRECISION 0"
                    pos = src.index("(")
                    cases.append((src, [
                        ("parser.parse_error", "warning", pos, pos+1),
                        (INVALID, "error", len(broken)+len(gap), len(src)),
                        ("semantic.error_node", "error", 0, len(broken)),
                    ]))
        check_matrix(self, cases)
