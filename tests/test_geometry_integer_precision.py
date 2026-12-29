"""Integer-only geometry fields must not inherit binary64 rounding."""

from tests.parser_checks import CrossParserChecks, check_matrix


PREFIX = "LAYER M 1\nLAYER V 2\n"
FRACTION = "1.00000000000000001"
BAD = (FRACTION, "0.99999999999999999999", "100000000000000001e-17", "1e-400", "1e310")
GOOD = ("1", "1.0", "10e-1", "104857.5e1")


def case(expr, code=None, site=None):
    src = PREFIX + expr + "\nLAYER Kept 3"
    if code is None:
        return src, []
    start = src.rindex(site, len(PREFIX))
    return src, [("semantic." + code, "error", start, start + len(site))]


class GeometryIntegerPrecision(CrossParserChecks):
    def test_physical_layer_ids(self):
        templates = (
            ("X = COPY {}", "copy.layer_kind"),
            ("X = DFM SHIFT {} BY 0 0", "dfm_shift.layer_kind"),
            ("X = DFM OR {} V", "dfm_or.layer_kind"),
            ("X = AREA {} > 2", "polygon_selection.layer_number"),
            ("X = WITH WIDTH {} > 2", "width.layer_number"),
            ("X = {} WITH NEIGHBOR > 2 SPACE < 3", "neighbor.layer_number"),
            ("X = EXTENTS {}", "extents.layer_number"),
            ("DRC PRINT AREA {}", "drc_print.layer_kind"),
            ("TEXT mark 1 2 {}", "layout_shape.layer_number"),
            ("POLYGON 0 0 0 1 1 0 {}", "layout_shape.layer_number"),
        )
        cases = []
        for template, code in templates:
            cases.extend(case(template.format(x), code, x) for x in BAD + ("1048576", "1048575.00000000001"))
            cases.extend(case(template.format(x)) for x in GOOD + ("0e-500",))
        check_matrix(self, cases, strict=True)

    def test_integer_measurements_and_offsets(self):
        templates = (
            ("X = AND M > {}", "boolean.count", ""),
            ("X = VERTEX M > {}", "polygon_selection.count", "> "),
            ("X = WITH NEIGHBOR M > {} SPACE < 3", "neighbor.count", "> "),
            ("X = M WITH EDGE (ANGLE V == 0) > {}", "with_edge.count", "> "),
            ("X = OFFGRID M {}", "offgrid.resolution", ""),
            ("X = OFFGRID M 2 OFFSET {} 0", "offgrid.offset", ""),
        )
        cases = []
        for template, code, prefix in templates:
            cases.extend(case(template.format(x), code, prefix + x) for x in BAD)
            cases.extend(case(template.format(x)) for x in GOOD + ("1048576",))
        check_matrix(self, cases, strict=True)

    def test_groups_aliases_and_real_fields(self):
        grouped = "(+ /* sign */\n" + FRACTION + ")"
        cases = [
            case("X = AND M > " + grouped, "boolean.count", grouped),
            case("X = OFFGRID M " + grouped, "offgrid.resolution", grouped),
            case("X = COPY " + grouped, "copy.layer_kind", grouped),
            case("VARIABLE NumL " + FRACTION + "\nX = COPY NumL", "copy.layer_kind", "NumL"),
            case("X = VERTEX M > " + FRACTION + " < 1", "polygon_selection.count", "> " + FRACTION),
            case("X = OFFGRID M (10 * 0.1)"),
            case("X = OFFGRID M + // resolution\n(1.0)"),
            case("X = AND M > +\n(2)"),
            case("X = COPY -\n(1.0)", "copy.layer_kind", "-\n(1.0)"),
            case("LVS SOFTCHK MAXIMUM RESULTS +\n(2)"),
            case("X = OFFGRID M 2 REGION " + FRACTION),
            case("X = AREA M > " + FRACTION),
            case("X = WITH NEIGHBOR M > 1 SPACE < " + FRACTION),
        ]
        check_matrix(self, cases, strict=True)

    def test_distinct_large_count_endpoints(self):
        cases = []
        for op, tail, code in (
            ("VERTEX M", "", "polygon_selection.interval"),
            ("WITH NEIGHBOR M", " SPACE < 3", "neighbor.interval"),
            ("M WITH EDGE (ANGLE V == 0)", "", "with_edge.interval"),
        ):
            for lo, hi in (("9007199254740992", "9007199254740993"),
                           ("99999999999999999", "1e17"),
                           ("18446744073709551616.0", "184467440737095516170e-1")):
                expr = "X = " + op
                cases.append(case(f"{expr} > {lo} <= {hi}{tail}"))
                cases.append(case(f"{expr} <= {hi} > {lo}{tail}"))
                cases.append(case(f"{expr} >= {hi} <= {lo}{tail}", code, "<= " + lo))
                cases.append(case(f"{expr} <= {lo} >= {hi}{tail}", code, ">= " + hi))
        check_matrix(self, cases, strict=True)

    def test_long_integer_input(self):
        huge = "9" * 5000
        zeros = "0" * 5000
        check_matrix(self, [
            case("X = COPY " + huge, "copy.layer_kind", huge),
            case("X = OFFGRID M " + huge, "offgrid.resolution", huge),
            case("X = COPY " + zeros + "1048575"),
            case("X = COPY " + zeros),
        ], strict=True)

    def test_unclosed_groups_keep_next_directive(self):
        cases = []
        for expr in ("X = DFM ANALYZE M NUMWIN ", "X = OFFGRID M ", "X = DFM FILL Plan VERSION "):
            for partial in ("(", "(+ 1", "+\n("):
                broken = expr + partial
                src = PREFIX + broken + "\nPRECISION 0"
                pos = src.index("(")
                cases.append((src, [
                    ("parser.parse_error", "warning", pos, pos + 1),
                    ("semantic.directive.invalid_value", "error", src.index("PRECISION"), len(src)),
                    ("semantic.error_node", "error", len(PREFIX), len(PREFIX) + len(broken)),
                ]))
        check_matrix(self, cases)

    def test_unclosed_count_points_to_opener_across_trivia(self):
        for gap in (" // count\r\n\r\n", "\n/* count */\n  "):
            broken = "X = OFFGRID M (+ 1"
            src = PREFIX + broken + gap + "PRECISION 0"
            pos = src.index("(")
            check_matrix(self, [(src, [
                ("parser.parse_error", "warning", pos, pos + 1),
                ("semantic.directive.invalid_value", "error", src.index("PRECISION"), len(src)),
                ("semantic.error_node", "error", len(PREFIX), len(PREFIX) + len(broken)),
            ])])
