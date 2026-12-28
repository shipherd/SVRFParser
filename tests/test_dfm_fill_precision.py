"""Literal output numbers, scalar versions and DFM FILL recovery."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_dfm_space_fill import SHAPE, STACK


NUMBER = "semantic.dfm_fill.stack_number"
VERSION = "semantic.dfm_fill.version"
INVALID = "semantic.directive.invalid_value"
SPEC = "DFM SPEC FILL Plan RECTFILL 0 0 1 1\n"
FILL = "X = DFM FILL Plan "
OUTPUT = SHAPE + STACK + '"Group" OUTPUT '


def field_case(prefix, field, tail, code=None):
    start = len(prefix)
    want = [(code, "error", start, start + len(field))] if code else []
    return prefix + field + tail, want


class DfmFillPrecisionTests(CrossParserChecks):
    def test_positive_integer_fields(self):
        valid = ("1", "+ /* 2.5 */\n 1.20e1", "(- -2)", "100.00e-2", "9007199254740993", "1e308")
        invalid = ("0", "- /* 8 */\n 1", "0.99999999999999999", "9007199254740992.5",
                   "(+ /* 1 */ 1.00000000000000001)", "+ // 3\r\n 100000000000000001e-17")
        overflow = ("1e309", "9" * 310, "+ /* 2 */ 1e-500")
        cases = []
        for value in valid + invalid + overflow:
            cases.append(field_case(OUTPUT, value, ' VIA Low "Tile"\n' + FILL + "Low",
                                    None if value in valid else NUMBER))
            code = INVALID if value in overflow else VERSION if value in invalid else None
            cases.append(field_case(SPEC + FILL + "VERSION ", value, " COMPRESS", code))
        for prefix, tail, code in ((OUTPUT, ' Low "Tile"\n', NUMBER), (SPEC + FILL + "VERSION ", " COMPRESS ", VERSION)):
            src, want = field_case(prefix, "+ /* 2 */ 1.00000000000000001", tail + "DRC MAXIMUM RESULTS -1", code)
            cases.append((src, want + [(INVALID, "error", len(src) - 2, len(src))]))
        check_matrix(self, cases, strict=True)

    def test_output_identity_and_selection(self):
        first = OUTPUT + '9007199254740992 Low "Tile" OUTPUT '
        tail = ' High "Tile"\n' + FILL + "Low High"
        cases = [
            field_case(first, "9007199254740993.0", tail),
            field_case(first, "+90071992547409920e-1", tail, NUMBER),
            field_case(OUTPUT, "1.00000000000000001", ' Low "Tile" OUTPUT 1 High "Tile"', NUMBER),
            field_case(OUTPUT + '+1 Low "Tile"\n' + FILL, "Missing", "", "semantic.dfm_fill.output"),
        ]
        check_matrix(self, cases, strict=True)

    def test_version_folding_and_real_fields(self):
        prefix = "VARIABLE N 3\n" + SPEC + FILL + "VERSION "
        cases = [field_case(prefix, value, " COMPRESS", code) for value, code in (
            ("(N + 1)", None), ("(N / 2)", VERSION), ("CEIL(1.25)", None),
            ("PRECISION + 1", None), ("(1.00000000000000001 + 0)", None),
            ("(1e200 * 1e200)", INVALID), ("(1 / 0)", "semantic.numeric.domain"),
            ("Missing", "semantic.reference.scalar_undefined"),
        )]
        cases.append((SPEC + FILL + "ENVELOPE 1.25", []))
        check_matrix(self, cases, strict=True)

    def test_missing_version_keeps_next_directive(self):
        cases = []
        for suffix, gap, site in (("", " ", "DRC"), (" +", " ", "+"), (" -", " // next\n", "-"),
                                  (" + /* 1 */ COMPRESS", "\n", "COMPRESS")):
            bad = FILL + "VERSION" + suffix
            src = bad + gap + "DRC MAXIMUM RESULTS -1"
            start = src.index(site)
            cases.append((src, [
                ("parser.parse_error", "warning", start, start + len(site)),
                (INVALID, "error", len(src) - 2, len(src)),
                ("semantic.error_node", "error", 0, len(bad)),
            ]))
        check_matrix(self, cases)
