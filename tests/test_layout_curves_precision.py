"""Literal vertex counts, real sampling distances and curve field boundaries."""

from tests.parser_checks import CrossParserChecks, check_matrix


CIRCLE = "LAYOUT CONVERT CIRCLE "
SAMPLE = "LAYOUT CONVERT MULTIGON SAMPLE "
INVALID = "semantic.directive.invalid_value"
FRACTION = "4.00000000000000001"


def invalid(prefix, field, tail="\nLAYER Kept 7"):
    return prefix + field + tail, [(INVALID, "error", len(prefix), len(prefix) + len(field))]


class LayoutCurvesPrecisionTests(CrossParserChecks):
    def test_vertex_count_and_minimum(self):
        cases = [(CIRCLE + field + "\nLAYER Kept 7", []) for field in (
            "AUTO", "4", "4.0", "+ /* sign */\n 40e-1", ".04e2", "9007199254740993", "1e308",
        )]
        cases.extend(invalid(CIRCLE, field) for field in (
            "3", "- // sign\n 4", "3.99999999999999999", FRACTION, "9007199254740992.5",
            "+ /* sign */\n " + FRACTION, "+ // sign\r\n 400000000000000001e-17",
            "1e-400", "+\n1e309", "9" * 5000,
        ))
        check_matrix(self, cases, strict=True)

    def test_sampling_distances(self):
        cases = []
        for method in ("DEVIATION", "EDGELENGTH"):
            prefix = SAMPLE + method + " "
            for field in (".25", FRACTION, "(+ /* sign */\n .15)", "1e-300"):
                cases.append((prefix + field + " " + CIRCLE + "AUTO", []))
            cases.append(invalid(prefix, "-\n.25"))
            for field in ("0", "+\n1e309", "- /* sign */ 1e-400"):
                cases.append(invalid(prefix + "(", field, ")\n" + CIRCLE + "4"))
        check_matrix(self, cases, strict=True)

    def test_adjacent_operations(self):
        cases = []
        for following in ("AND 1 > 2", "AND 1 2", "(1) AND > 2", "1 SIZE BY 2",
                          "WITH NEIGHBOR 1 > 2 SPACE < 3", "1 WITH NEIGHBOR > 2 SPACE < 3",
                          "(1) WITH NEIGHBOR 2 > 2 SPACE < 3", "AUTO = COPY 1"):
            cases.append((CIRCLE + "AUTO " + following, []))
            cases.append(invalid(CIRCLE, "+\n" + FRACTION, " " + following))
            cases.append((SAMPLE + "DEVIATION (+ .25) " + following, []))
        check_matrix(self, cases, strict=True)

    def test_malformed_fields_keep_following_statement(self):
        cases = []
        for prefix, field, site, gap in (
            (CIRCLE, "+", "+", "\n1 WITH NEIGHBOR > 2 SPACE < 3\n"),
            (CIRCLE, "(+ 4)", "(", "\n"), (CIRCLE, "4 + 1", "+", "\n"),
            (SAMPLE + "DEVIATION ", "-", "-", "\n(1) AND > 2\n"),
            (SAMPLE + "DEVIATION ", "(-", "-", "\n"),
            (SAMPLE + "EDGELENGTH ", "(+ .5", "PRECISION", "\n"),
            (SAMPLE + "DEVIATION ", "(.25 + 1)", "+", "\n"),
        ):
            broken = prefix + field
            src = broken + gap + "PRECISION 0"
            start = src.index(site, len(prefix))
            cases.append((src, [
                ("parser.parse_error", "warning", start, start + len(site)),
                (INVALID, "error", len(broken) + len(gap), len(src)),
                ("semantic.error_node", "error", 0, len(broken)),
            ]))
        check_matrix(self, cases)
