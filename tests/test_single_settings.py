"""Closed settings that may occur only once per active configuration."""

from itertools import product

from svrf_parser.command_dictionary import COMMANDS, SINGLE_SETTINGS
from tests.parser_checks import CrossParserChecks, check_matrix


EXACT = "LVS EXACT SUBTYPES"
STRICT = "LVS STRICT SUBTYPES"
SWITCHES = (EXACT, STRICT)
DUPLICATE = "semantic.directive.duplicate"


class SingleSettingsTests(CrossParserChecks):
    def test_every_registered_setting(self):
        conditional = []
        for head in sorted(SINGLE_SETTINGS):
            with self.subTest(head=head):
                cmd = COMMANDS[head]
                if cmd.route == "filename":
                    first, second = "First.rpt", "Next.rpt"
                else:
                    self.assertEqual(cmd.route, "closed")
                    first, second = " ".join(cmd.forms[0]), " ".join(cmd.forms[-1])
                first, second = head + " " + first, head + " " + second
                src = first + "\n" + second
                self.check(src, DUPLICATE, second)
                self.check("#IFDEF ALT\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
                prefix = "#IFDEF ALT\n" + first + "\n#ENDIF\n"
                conditional.append((prefix + second, len(prefix)))
        for strict in (False, True):
            severity = "error" if strict else "warning"
            check_matrix(self, [
                (src, [(DUPLICATE, severity, start, len(src))])
                for src, start in conditional
            ], strict=strict)

    def test_repeatable_choices_remain_repeatable(self):
        for row in ("DRC INCREMENTAL CONNECT WARNING ENABLE", "PERC WARNING OPTION INCLUDE_UNUSED_NET_CONTEXT"):
            self.check(row + "\n" + row)

    def check_duplicate(self, src, repeated, *, possible=False):
        self.trees(src)
        start = src.rindex(repeated)
        for strict in (False, True):
            with self.subTest(strict=strict):
                severity = "warning" if possible and not strict else "error"
                self.check_diagnostics(src, [
                    (DUPLICATE, severity, start, start + len(repeated)),
                ], strict=strict)

    def test_independent_switches(self):
        for exact, strict in product(("YES", "NO"), repeat=2):
            a, b = EXACT + " " + exact, STRICT + " " + strict
            for src in (a + " " + b, b + "\n" + a):
                with self.subTest(src=src):
                    self.trees(src)
                    self.check_diagnostics(src, [], strict=True)

    def test_identical_and_conflicting_duplicates(self):
        for head in SWITCHES:
            first = head + " YES"
            for repeated in (first, head.lower() + " no"):
                with self.subTest(repeated=repeated):
                    src = first + "\n  " + repeated + " // end"
                    self.check_duplicate(src, repeated)

    def test_conditional_overlap(self):
        for head in SWITCHES:
            with self.subTest(head=head):
                repeated = head + " NO"
                src = "#IFDEF FLAG\n" + head + " YES\n#ENDIF\n" + repeated
                self.check_duplicate(src, repeated, possible=True)

    def test_exclusive_arms_and_exhaustive_coverage(self):
        for head in SWITCHES:
            with self.subTest(head=head):
                yes, no = head + " YES", head + " NO"
                arms = f"#IFDEF FLAG\n{yes}\n#ELSE\n{no}\n#ENDIF"
                self.trees(arms)
                self.check_diagnostics(arms, [], strict=True)
                self.check_duplicate(arms + "\n" + yes, yes)

    def test_malformed_settings_do_not_count_as_occurrences(self):
        for head in SWITCHES:
            valid = head + " YES"
            for tail, code in (("", "missing_argument"), (" MAYBE", "invalid_value"),
                               (" YES NO", "argument_shape")):
                bad = head + tail
                for prefix, suffix in (("", "\n" + valid), (valid + "\n", "")):
                    src = prefix + bad + suffix
                    with self.subTest(src=src):
                        self.trees(src)
                        self.check_diagnostics(src, [
                            ("semantic.directive." + code, "error", len(prefix), len(prefix) + len(bad)),
                        ], strict=True)
