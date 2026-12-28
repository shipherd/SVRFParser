"""Independent tolerance settings, scalar inputs and guarded range proofs."""

from tests.parser_checks import CrossParserChecks


FACTOR = "DRC TOLERANCE FACTOR"
NAR = FACTOR + " NAR"
FACTORS = (FACTOR, FACTOR + " NOT", NAR)
ANGLE = "DRC TOLERANCE LENGTH"
DISTANCES = ("DRC TOLERANCE COINCIDENT EDGE", "DRC TOLERANCE WITH EDGE")
DUPLICATE = "semantic.directive.duplicate"
PREFIX = "semantic.drc_tolerance."


class ToleranceEdges(CrossParserChecks):
    def test_local_scope_configuration(self):
        def body(commands):
            return f"DFM SPEC SVRF W (I : Q) [/*\n{commands}\nQ = COPY I\n*/]"

        for first, last in ((FACTOR + " 0.1", FACTOR + " 0.2"), ("PRECISION 1000", "PRECISION 2000"),
                            ("PERC PATTERN PATH First", "PERC PATTERN PATH Second")):
            with self.subTest(first=first):
                self.check(first + "\n" + body(last))
                self.check(body(first + "\n" + last), DUPLICATE, last)
        self.check(body("VARIABLE T 1 2\n" + FACTOR + " T"), PREFIX + "arity", "T")
        self.check(body("LVS COMPARE CASE NAMES\nPERC PATTERN PATH First"),
                   "semantic.perc.pattern_case_required", "PERC PATTERN PATH First")

    def test_independent_settings(self):
        self.check("\n".join(head + " 0.25" for head in FACTORS + (ANGLE, *DISTANCES) * 2))
        for head in FACTORS:
            with self.subTest(head=head):
                first = head + " 0.25"
                last = head.lower() + " 0.5"
                self.check(first + "\n" + first, DUPLICATE, first, strict=False)
                self.check(first + "\n  " + last + " // trailing", DUPLICATE, last, strict=False)

    def test_configuration_coverage(self):
        for head in FACTORS:
            with self.subTest(head=head):
                a, b = head + " 0.25", head + " 0.5"
                arms = f"#IFDEF Toggle\n{a}\n#ELSE\n{b}\n#ENDIF"
                self.check(arms)
                self.check(arms + "\n" + a, DUPLICATE, a, strict=False)
                one = f"#IFDEF Toggle\n{a}\n#ENDIF\n"
                self.check(one + f"#IFNDEF toggle\n{b}\n#ENDIF")
                self.check(one + b, DUPLICATE, b, strict=False, severity="warning")
                self.check(one + b, DUPLICATE, b)
                self.check(f"#UNDEFINE Toggle\n{one}{b}")
                self.check(f"#DEFINE Toggle\n{a}\n#IFNDEF Toggle\n{head} -1\n#ENDIF")
                self.check(f"#IFDEF Toggle\n#IFNDEF Toggle\n{a}\n{b}\n#ENDIF\n#ENDIF\n{b}")

    def test_scalar_shape_at_use(self):
        for head in (*FACTORS, ANGLE, *DISTANCES):
            for decl in ("VARIABLE Qval 1 2", 'VARIABLE Qval "x" "y"'):
                with self.subTest(head=head, decl=decl):
                    for expr in ("Qval", "MIN(0.5, ABS(Qval))"):
                        self.check(f"{decl}\n{head} {expr}", PREFIX + "arity", "Qval")
            self.check(f"VARIABLE Qval ENVIRONMENT\n{head} MAX(Qval, 0.5)")
            self.check(f'VARIABLE Qval "unresolved"\n{head} Qval')
        self.check(f"VARIABLE Qval 1 2\nDMACRO Hold Qval {{ {NAR} Qval }}")
        self.check(f"VARIABLE Qval 1 2\n{FACTOR} MAX(0, MIN(Qval))",
                   "semantic.numeric.arity", "MIN(Qval)")

    def test_guarded_shapes(self):
        decls = "#IFDEF Pick\nVARIABLE WidthQ 2 3\n#ELSE\nVARIABLE WidthQ 0.25\n#ENDIF\n"
        self.check(decls + f"#IFNDEF Pick\n{NAR} WidthQ\n#ENDIF")
        self.check(decls + f"#IFDEF Pick\n{NAR} WidthQ\n#ENDIF", PREFIX + "arity", "WidthQ")
        self.check(decls + NAR + " WidthQ")
        self.check("#UNDEFINE Pick\n" + decls + NAR + " WidthQ")
        both = "#IFDEF Pick\nVARIABLE WidthQ 1 2\n#ELSE\nVARIABLE WidthQ 3 4 5\n#ENDIF\n"
        self.check(both + NAR + " ABS(widthq)", PREFIX + "arity", "widthq")
        self.check(f"{NAR} WidthQ\nVARIABLE WIDTHQ 1 2", "semantic.variable.before_definition", "WidthQ")

    def test_boundaries_and_nested_expressions(self):
        for head, good, bad, domain in (
            (ANGLE, "180", "181", "angle"),
            *((head, "0", "-1", "distance") for head in DISTANCES),
            *((head, "0.01", "0", "factor") for head in FACTORS[:2]),
            (NAR, "0", "1", "ratio"),
        ):
            with self.subTest(head=head):
                self.check(head + " " + good)
                self.check(head + " " + bad, PREFIX + domain, bad)
                expr = "MAX(ShiftQ, MIN(ShiftQ, 0))"
                self.check(f"VARIABLE ShiftQ {bad}\n{head} {expr}", PREFIX + domain, expr)
        for expr, code, site in (("MAX(1, ABS(0, 1))", "arity", "ABS(0, 1)"),
                                 ("MIN(1, SQRT(-1))", "domain", "SQRT(-1)")):
            self.check(NAR + " " + expr, "semantic.numeric." + code, site)

    def test_only_proven_range_failures(self):
        for head, left, right, domain in (
            (ANGLE, -1, 181, "angle"),
            (DISTANCES[0], -2, -1, "distance"),
            (FACTOR, 0, -1, "factor"),
            (NAR, -1, 1, "ratio"),
        ):
            with self.subTest(head=head):
                decls = f"#IFDEF Pick\nVARIABLE Qval {left}\n#ELSE\nVARIABLE Qval {right}\n#ENDIF\n"
                self.check(decls + head + " Qval", PREFIX + domain, "Qval")
        decls = ("#IFDEF Pick\nVARIABLE Qa 1\nVARIABLE Qb 1\n"
                 "#ELSE\nVARIABLE Qa 3\nVARIABLE Qb 3\n#ENDIF\n")
        expr = "MAX(0, ABS(Qa - Qb))"
        self.check(decls + FACTOR + " " + expr, PREFIX + "factor", expr)
        self.check(decls + NAR + " " + expr)
        self.check(decls + NAR + " (Qa - 1)")
        self.check("#DEFINE Pick\n" + decls + NAR + " (Qa - 1)")
        self.check(decls + NAR + " (Qa / (Qb - 1))")
        self.check(decls + NAR + " (Qa / 0)", "semantic.numeric.domain", "(Qa / 0)")
        independent = ("#IFDEF Pick\nVARIABLE Qa 1\n#ELSE\nVARIABLE Qa 4\n#ENDIF\n"
                       "#IFDEF Other\nVARIABLE Qb 2\n#ELSE\nVARIABLE Qb 3\n#ENDIF\n")
        expr = "ABS(Qa - Qb)"
        self.check(independent + NAR + " " + expr, PREFIX + "ratio", expr)
        self.check(independent + FACTOR + " " + expr)
