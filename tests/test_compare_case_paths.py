"""Prerequisites for strict LVS comparison across configurations."""

from itertools import product

from tests.parser_checks import CrossParserChecks, check_matrix


COMPARE = "LVS COMPARE CASE"
ALL = COMPARE + " YES"
STRICT = COMPARE + " STRICT YES"
LAYOUT = "LAYOUT CASE YES"
SOURCE = "SOURCE CASE YES"
REQUIRED = "semantic.lvs_compare_case.strict"


class CompareCasePaths(CrossParserChecks):
    def test_each_input_defaults_off_independently(self):
        cases = []
        for layout, source in product((None, "NO", "YES"), repeat=2):
            rows = [STRICT]
            if layout:
                rows.append("LAYOUT CASE " + layout)
            rows.append(ALL)
            if source:
                rows.append("SOURCE CASE " + source)
            text = "\n".join(rows)
            start = text.index(ALL)
            want = [] if layout == source == "YES" else [(REQUIRED, "error", start, start + len(ALL))]
            cases.append((text, want))
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_only_full_comparison_with_enforcement(self):
        self.check(STRICT)
        for setting in ("NO", "NAMES", "TYPES SUBTYPES VALUES"):
            self.check(f"{STRICT}\n{COMPARE} {setting}")
        self.check(ALL)
        self.check(ALL + "\n" + COMPARE + " STRICT NO")
        self.check(ALL + "\n" + SOURCE + "\n" + STRICT + "\n" + LAYOUT)
        full = COMPARE + " NAMES TYPES SUBTYPES VALUES"
        self.check(full + "\n" + STRICT, REQUIRED, full)
        self.check(f"{ALL}\n{STRICT}".lower(), REQUIRED, ALL.lower())

    def test_preservation_does_not_enable_input_case(self):
        self.check(f"{SOURCE}\nLAYOUT PRESERVE CASE YES\n{STRICT}\n{ALL}", REQUIRED, ALL)

    def test_invalid_switches_do_not_enable_enforcement(self):
        self.check(STRICT + "\n" + ALL + " NO", "semantic.directive.argument_shape", "NO")
        self.check(ALL + "\n" + STRICT + " NO", "semantic.directive.argument_shape", STRICT + " NO")
        self.check(STRICT + "\n" + COMPARE + ' "YES"', "semantic.directive.invalid_value", '"YES"')

    def test_shared_and_disjoint_guards(self):
        guarded = f"#IFDEF Opt\n{STRICT}\n#ENDIF\n"
        self.check(guarded + f"#IFNDEF Opt\n{ALL}\n#ENDIF")
        self.check(guarded + f"#IFDEF Opt\n{ALL}\n#ENDIF", REQUIRED, ALL, strict=False)
        self.check(guarded + ALL + f"\n#IFDEF Opt\n{SOURCE}\n{LAYOUT}\n#ENDIF")
        self.check(f"#DEFINE Opt\n{ALL}\n#IFNDEF Opt\n{STRICT}\n#ENDIF")

    def test_inputs_only_needed_on_guard_intersection(self):
        text = f"#IFDEF Opt\n{ALL}\n#ENDIF\n#IFDEF Extra\n{STRICT}\n#ENDIF\n"
        self.check(text + f"#IFDEF Extra\n#IFDEF Opt\n{LAYOUT}\n{SOURCE}\n#ENDIF\n#ENDIF")
        self.check(text + f"#IFDEF Extra\n#IFNDEF Opt\n{LAYOUT}\n{SOURCE}\n#ENDIF\n#ENDIF",
                   REQUIRED, ALL, strict=False, severity="warning")

    def test_partial_coverage_and_promotion(self):
        for text in (f"{ALL}\n#IFDEF Opt\n{STRICT}\n#ENDIF",
                     f"{ALL}\n{STRICT}\n{LAYOUT}\n#IFDEF Opt\n{SOURCE}\n#ELSE\nSOURCE CASE NO\n#ENDIF",
                     f"#IFDEF Opt\n{ALL}\n#ENDIF\n#IFDEF Extra\n{STRICT}\n#ENDIF"):
            with self.subTest(text=text):
                self.check(text, REQUIRED, ALL, strict=False, severity="warning")
                self.check(text, REQUIRED, ALL)

    def test_both_inputs_must_hold_on_the_same_path(self):
        base = f"{ALL}\n{STRICT}\n"
        self.check(base + f"#IFDEF Opt\n{LAYOUT}\n#ELSE\n{SOURCE}\n#ENDIF", REQUIRED, ALL, strict=False)
        self.check(base + f"{SOURCE}\n#IFDEF Opt\n{LAYOUT}\n#ELSE\n{LAYOUT}\n#ENDIF")
        self.check(f"{ALL}\n#IFDEF Opt\n{STRICT}\n#ELSE\n{STRICT}\n#ENDIF", REQUIRED, ALL, strict=False)

    def test_strict_does_not_set_comparison_fields(self):
        duplicate = "LVS DEVICE TYPE NMOS UnitAlias unitalias"
        self.check(STRICT + "\n" + duplicate, "semantic.lvs_device.duplicate_type", "unitalias")
