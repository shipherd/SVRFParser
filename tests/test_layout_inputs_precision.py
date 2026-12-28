"""Exact integer fields in layout inputs and their statement boundaries."""

from tests.parser_checks import CrossParserChecks, check_matrix


SECONDARY = "LAYOUT PRIMARY2 Cell\nLAYOUT SYSTEM2 GDSII\n"
PATHS = ("LAYOUT PATH Db", SECONDARY + "LAYOUT PATH2 Db")
CONSTANTS = ("LAYOUT PATH WIDTH MULTIPLE", "LAYOUT PATH EXTENSION MULTIPLE",
             "LAYOUT PLACEMENT MULTIPLE", PATHS[1] + "\nLAYOUT BUMP2")
FRACTION = "1.00000000000000001"
BAD = "semantic.directive.invalid_value"


def finding(src, site, code=BAD):
    start = src.rindex(site)
    return code, "error", start, start + len(site)


def case(command, site=None, code=BAD):
    src = command + "\nLAYER Kept 3"
    return src, [] if site is None else [finding(src, site, code)]


class LayoutInputsPrecision(CrossParserChecks):
    def test_integer_literals(self):
        templates = [head + " {}" for head in CONSTANTS]
        for path in PATHS:
            templates.extend((path + " PREC {} 7", path + " PREC 7 {}"))
        cases = []
        for template in templates:
            for value in (FRACTION, "0.99999999999999999", "100000000000000001e-17",
                          "1e310", "1e-400", "(+ /* split */\n" + FRACTION + ")",
                          "(+\n(1e310))", "(-\n2)", "0", "(7 / 2)", "(1 + 1e-400)",
                          "(1e308 * 2)", "9" * 5000, "9007199254740992.5"):
                cases.append(case(template.format(value), value))
            for value in ("2.0", "40e-1", "2.5e1", "(+\n(2))", "(10 * .1)"):
                cases.append(case(template.format(value)))
            cases.append(case(template.format("(1 / 0)"), "(1 / 0)", "semantic.numeric.domain"))
        check_matrix(self, cases, strict=True)

    def test_scalar_roles(self):
        cases = [case("LAYOUT MAGNIFY .75")]
        for path in PATHS:
            cases.extend([
                case(path + " PREC " + FRACTION + " BUMP -.5 MAGX .25 MAGY 1.25"),
                case(path + " PREC .5 Other MAG .25"),
                case(path + " PREC 1.5\n24-Other MAG AUTO"),
                case(path + " PREC (3 - 1)"),
                case("VARIABLE Factor ENVIRONMENT\n" + path + " PREC Factor (Factor)"),
                case("VARIABLE Factor .5\n" + path + " PREC 7 (Factor)", "(Factor)"),
                case("VARIABLE Resolution 3\n" + path + " PREC Resolution 7"),
                case(path + " PREC Missing 7", "Missing", "semantic.reference.scalar_undefined"),
            ])
        for head in CONSTANTS:
            cases.append(case("VARIABLE Factor 2\n" + head + " Factor", "Factor"))
        src = "LAYOUT PATH PREC 7 " + FRACTION
        cases.append((src, [finding(src, FRACTION),
                            finding(src, "PREC 7 " + FRACTION, "semantic.layout_input.filename")]))
        check_matrix(self, cases, strict=True)

    def test_split_signs_and_following_statements(self):
        cases = []
        signed = "+ // sign\n(" + FRACTION + ")"
        for head in CONSTANTS:
            cases.append(case(head + " " + signed, signed))
        for path in PATHS:
            for sep in (" ", "\n"):
                cases.append(case(path + sep + "PREC " + signed + " 7", signed))
                cases.append(case(path + sep + "PREC +\n(3) (4) MAG AUTO"))
            for following in ("2 + 3", "(2) + 3", "PREC = COPY 1", "LAYOUT PATH WIDTH MULTIPLE 2"):
                cases.append(case(path + " PREC .5\n" + following))
        check_matrix(self, cases, strict=True)
        for following in ("PREC - 2", "PREC +\n(2)", "PREC + 2 + 3"):
            tree, _ = self.trees("VARIABLE PREC 7\nLAYOUT PATH Db\n" + following)
            self.assertEqual(tree.statements[1].source_text, "LAYOUT PATH Db")
            self.assertEqual(len(tree.statements), 3)

    def test_broken_fields_keep_next_directive(self):
        cases = []
        broken_fields = (("(", "("), ("(+ 1", "("), ("(+\n2", "("), ("(2 + )", ")"))
        for head in (*CONSTANTS[:3], "LAYOUT PATH Db PREC", "LAYOUT PATH Db PREC 7"):
            partials = broken_fields + (("+\n(", "("), ("-", "-"), ("3 +", "3"))
            if head.endswith(" 7"):
                # A signed denominator must be grouped to distinguish it from arithmetic.
                partials = broken_fields
            for partial, token in partials:
                broken = head + " " + partial
                pos = broken.rindex(token)
                for tail, site in ((" LAYOUT MAGNIFY 0", "0"), ("\nPRECISION 0", "PRECISION 0")):
                    src = broken + tail
                    cases.append((src, [
                        ("parser.parse_error", "warning", pos, pos + 1),
                        finding(src, site),
                        ("semantic.error_node", "error", 0, len(broken)),
                    ]))
        for gap, keyword, command, site in ((" ", "LAYOUT", "LAYOUT MAGNIFY 0", "0"),
                                             ("\n", "PRECISION", "PRECISION 0", "PRECISION 0")):
            broken = "LAYOUT PATH Db PREC"
            src = broken + gap + command
            pos = len(broken + gap)
            cases.append((src, [
                ("parser.parse_error", "warning", pos, pos + len(keyword)),
                finding(src, site),
                ("semantic.error_node", "error", 0, len(broken)),
            ]))
        check_matrix(self, cases)
