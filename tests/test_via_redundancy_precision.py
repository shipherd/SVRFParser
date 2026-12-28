"""Count literals, scalar expressions and statement boundaries for redundant vias."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_via_redundancy import COUNT, SPEC


HEAD = "X = " + COUNT + " Mix "
FOLLOW = "VARIABLE Kept 4"
BAD_COUNT = "semantic.via.count"
INTERVAL = "semantic.via.interval"


class ViaCountPrecision(CrossParserChecks):
    def test_count_matrix(self):
        cases = []

        def add(tail, code=None, site="", *, before="", after=""):
            src = SPEC + before + HEAD + tail + after + "\n" + FOLLOW
            pos = src.rindex(site) if code else 0
            cases.append((src, [(code, "error", pos, pos + len(site))] if code else []))

        for value in ("-0", "0e999", "+ /* 1.2 */ 90071992547409930e-1", "1e300",
                      "(0.5 + 0.5)", "(1.00000000000000001 + 0)"):
            add("== " + value)
        for value in ("1.00000000000000001", "9007199254740992.5", "99999999999999999e-17",
                      "(+ // 3\n2.00000000000000001)", "- /* 7 */ (- 90071992547409931e-1)",
                      "1e309", "+ /* 4 */ (1e-400)", "-1e999", "9" * 320, "(3 / 2)"):
            add("== " + value + " RDB Results", BAD_COUNT, value)
        add("< -0", BAD_COUNT, "-0")
        add(">= 1.00000000000000001 < 1", BAD_COUNT, "1.00000000000000001")
        add(">= 0 < (1e308 * 2)", "semantic.directive.invalid_value", "(1e308 * 2)")
        add("== (1 / 0)", "semantic.numeric.domain", "(1 / 0)")
        add("== (N + 1)", before="VARIABLE N ENVIRONMENT\n")
        add("== AND", before="VARIABLE AND 1\n")
        add('== "N size"', before='VARIABLE "N size" ENVIRONMENT\n')
        add('== ("N size" * 2)', before='VARIABLE "N size" 1.5\n')
        add('== "N size"', BAD_COUNT, '"N size"', before='VARIABLE "N size" 1.5\n')
        add(">= 0 < N", before="#IFDEF F\nVARIABLE N 0\n#ELSE\nVARIABLE N 2\n#ENDIF\n")
        add("== 1e999", before="#UNDEFINE F\n#IFDEF F\n", after="\n#ENDIF")
        add("== 1e999", BAD_COUNT, "1e999", before="#DEFINE F\n#IFDEF F\n", after="\n#ENDIF")

        add(">= 9007199254740992 < 9007199254740993")
        add("<= 90071992547409930e-1 > (+ 9007199254740992.0)")
        add(">= 99999999999999999 < 1e17")
        add(">= 9007199254740993 <= 9007199254740992", INTERVAL, "<= 9007199254740992")
        add("<= 9007199254740992 >= + /* 4 */ 9007199254740993.0", INTERVAL,
            ">= + /* 4 */ 9007199254740993.0")
        add("> 9007199254740993 <= 90071992547409930e-1", INTERVAL, "<= 90071992547409930e-1")
        add("== 2 RDB LAYER.log 7 AREA > 1")
        add("== 2 7 COPY")
        add("== + // 7\n 90071992547409931e-1", BAD_COUNT, "+ // 7\n 90071992547409931e-1")
        check_matrix(self, cases, strict=True)

    def test_recovery_before_directive(self):
        cases = []
        for tail, site in (("==", "VARIABLE"), ("== +", "VARIABLE"), (">= 1 < (2", "("),
                           ("== 1 2", "2"), ("== 1 RDB Out 3", "3"), ("== 1 RDB", "VARIABLE")):
            for sep in (" ", "\n"):
                with self.subTest(tail=tail, sep=sep):
                    src = SPEC + HEAD + tail + sep + FOLLOW
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                    _, error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual(kept.source_text, FOLLOW)
                    pos = src.rindex(site)
                    cases.append((src, [("validation.parse_error", "error", pos, pos + len(site))]))
        check_matrix(self, cases, strict=True)
