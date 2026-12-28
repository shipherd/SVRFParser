"""SNAP grid spelling, scalar evaluation, and directive boundaries."""

from tests.parser_checks import CrossParserChecks, check_matrix


GRID = "semantic.drc.geometry_value"
INVALID = "semantic.directive.invalid_value"


def case(body, *issues):
    src = "LAYER W 1\n" + body
    want = []
    for code, site in issues:
        start = src.rindex(site)
        severity = "warning" if code == "parser.parse_error" else "error"
        want.append((code, severity, start, start + len(site)))
    return src, sorted(want)


class TransformsPrecision(CrossParserChecks):
    def test_snap_grids(self):
        rounded = "1.0000000000000001"
        large = "9007199254740992.5"
        signed = "+ // sign\r\n99999999999999999e-17"
        grouped = "(- /* outer */ (- // inner\n" + rounded + "))"
        tiny = "(- /* sign */ 1e-999)"
        huge = "9" * 320
        cases = [
            case(f"X=SNAP W {rounded} {large}", (GRID, rounded), (GRID, large)),
            case(f"X=SNAP W {signed}", (GRID, signed)),
            case(f"X=SNAP W 2\n{grouped}", (GRID, grouped)),
            case(f"X=SNAP W 1e999 {tiny}", (INVALID, "1e999"), (INVALID, tiny)),
            case(f"X=SNAP W {huge}", (INVALID, huge)),
            case("X=SNAP W (1e300*1e300) (10^500)", (INVALID, "(1e300*1e300)"), (INVALID, "(10^500)")),
            case("X=SNAP W 0 (1/2)", (GRID, "0"), (GRID, "(1/2)")),
            case("X=SNAP W 3 (-2)", (GRID, "(-2)")),
            case("X=SNAP W (2/0) ABS(1,2)", ("semantic.numeric.domain", "(2/0)"), ("semantic.numeric.arity", "ABS(1,2)")),
            case("X=SNAP W Missing", ("semantic.reference.scalar_undefined", "Missing")),
            case("VARIABLE N .5\nX=SNAP W (N*2) N", (GRID, "N")),
            case("VARIABLE N ENVIRONMENT\nX=SNAP W N (N+1)"),
            case("VARIABLE PRECISION 1\nX=SNAP W (+\nPRECISION)"),
            case("X=SNAP W 1.25e2 (+ /* sign */ 2000e-3)"),
            case("X=SNAP W 1e308 9007199254740993"),
            case(f"X=SNAP W 2 - /* subtraction */ {rounded}"),
            case(f"X=SNAP W {rounded}\nSNAP OFFGRID MAYBE", (GRID, rounded), (INVALID, "SNAP OFFGRID MAYBE")),
        ]
        for op in ("SHIFT W BY .125 2", "ROTATE W BY 1.5", "DEANGLE W .125",
                   "MAGNIFY W BY " + rounded, "EXPAND TEXT Pin BY " + rounded):
            cases.append(case("X=" + op))
        check_matrix(self, cases, strict=True)

    def test_recovery_keeps_directive(self):
        cases = []
        for fields, gap, directive, site in (
            ("", " ", "SNAP OFFGRID MAYBE", "SNAP"),
            (" +", " // sign\n", "SNAP OFFGRID MAYBE", "SNAP"),
            (" (1 + 2) -", "\n", "SNAP OFFGRID MAYBE", "SNAP"),
            (" 2 (+", " /* sign */\n", "PRECISION 0", "("),
            (" 1 2 3", " ", "SNAP OFFGRID MAYBE", "3"),
        ):
            bad = "X=SNAP W" + fields
            cases.append(case(bad + gap + directive + "\nKeep=COPY W",
                              ("semantic.error_node", bad), ("parser.parse_error", site), (INVALID, directive)))
        check_matrix(self, cases)
