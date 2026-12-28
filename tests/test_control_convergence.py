"""Last executed control writes over two independent symbolic inputs."""

from itertools import product

from tests.parser_checks import CrossParserChecks, check_matrix


SPLIT = "#IFDEF A\n#DEFINE Flag\n#ELSE\n#UNDEFINE Flag\n#ENDIF\n"
PROBE = "#IFDEF Flag\nCOPY MissingOn\n#ELSE\nCOPY MissingOff\n#ENDIF\n"


class ControlConvergence(CrossParserChecks):
    def check_table(self, writes, table):
        # Probe the join and each (A, B) row without assigning either input.
        cases = []
        rows = product(("#IFNDEF", "#IFDEF"), repeat=2)
        probes = [(PROBE, set(table))]
        for (a, b), defined in zip(rows, table, strict=True):
            probes.append((f"{a} A\n{b} B\n{PROBE}#ENDIF\n#ENDIF\n", {defined}))
        for probe, reachable in probes:
            src = "LAYER Base 1\n" + writes + probe
            want = []
            for state, name in ((True, "MissingOn"), (False, "MissingOff")):
                if state in reachable:
                    start = src.index(name)
                    want.append(("semantic.reference.undefined", "warning", start, start + len(name)))
            cases.append((src, want))
        check_matrix(self, cases)

    # Expected Flag values in (A, B) order: 00, 01, 10, 11.
    def test_repeated_guard(self):
        self.check_table(SPLIT + "#IFDEF A\n#UNDEFINE Flag\n#ENDIF\n",
                         (False, False, False, False))

    def test_nested_override(self):
        self.check_table(SPLIT + "#IFDEF A\n#IFNDEF B\n#UNDEFINE Flag\n#ENDIF\n#ENDIF\n",
                         (False, False, False, True))

    def test_complementary_definitions(self):
        self.check_table("#UNDEFINE Flag\n#IFDEF A\n#DEFINE Flag\n#ENDIF\n"
                         "#IFNDEF A\n#DEFINE Flag\n#ENDIF\n",
                         (True, True, True, True))

    def test_two_later_arms_shadow_both_earlier_writes(self):
        self.check_table(SPLIT + "#IFDEF B\n#UNDEFINE Flag\n#ELSE\n#UNDEFINE Flag\n#ENDIF\n",
                         (False, False, False, False))

    def test_one_later_arm_does_not_converge(self):
        self.check_table(SPLIT + "#IFDEF B\n#UNDEFINE Flag\n#ENDIF\n",
                         (False, False, True, False))

    def test_context_proves_the_guard_on_an_earlier_layer(self):
        for assign, test in (("#DEFINE Flag", "#IFDEF Flag"), ("#UNDEFINE Flag", "#IFNDEF Flag"),
                             ("#DEFINE Flag blue", "#IFDEF Flag BLUE")):
            prefix = f"LAYER Base 1\n#IFDEF A\n{assign}\n#ENDIF\n{test}\nWire = COPY Base\n#ENDIF\n"
            check = f"{test}\nCOPY Wire\n#ELSE\nCOPY Missing\n#ENDIF\n"
            self.check(prefix + "#IFDEF A\n" + check + "#ENDIF")
            self.check(prefix + "#IFDEF A\n" + check + "#ENDIF\nCOPY Wire",
                       "semantic.reference.conditional", "Wire", False, "warning")
