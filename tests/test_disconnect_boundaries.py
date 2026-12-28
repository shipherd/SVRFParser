"""Source-order checks for incremental connectivity resets."""

from itertools import product

from tests.parser_checks import CrossParserChecks, check_matrix


class DisconnectBoundaries(CrossParserChecks):
    layers = "LAYER Track 71\nLAYER Pad 72\nLAYER Stud 73\n"
    enabled = "DRC INCREMENTAL CONNECT YES\n"
    start = layers + enabled + "CONNECT Track\n"
    reset = "DISCONNECT\n"
    next_block = "CONNECT Pad\n"
    use = "Probe { NET AREA Track > 4 }\n"
    lost = "semantic.connect.lost_connectivity"
    conditional = "semantic.connect.conditional_lost_connectivity"

    def test_reset_applies_at_next_connect_not_at_disconnect(self):
        self.check(self.start + self.next_block + self.use)
        self.check(self.start + self.reset + self.use)
        self.check(self.start + self.reset + self.next_block + "CONNECT Track\n" + self.use)
        src = self.start + self.reset + self.next_block + self.use
        self.check(src, self.lost, "Track")
        self.check(src, self.lost, "Track", strict=False)

    def test_only_the_use_in_the_broken_interval_is_reported(self):
        src = (self.start + self.reset * 2 + "Early { NET AREA Track > 1 }\n"
               + self.next_block + "Marked = NET AREA Track > 2\n"
               + "CONNECT Track\n" + self.use)
        pos = src.index("Track", src.index("Marked"))
        self.check_diagnostics(src, [(self.lost, "error", pos, pos + len("Track"))])

    def test_original_aliases_and_contact_inputs(self):
        base = self.layers + self.enabled + "LAYER Route 71\nCONNECT Route Pad BY Stud\n" + self.reset
        self.check(base + self.next_block + self.use, self.lost, "Track")
        self.check(base + self.next_block + self.use.replace("Track", "Stud"), self.lost, "Stud")
        self.check(base + "CONNECT 71 Pad BY Stud\n" + self.use)

    def test_mode_and_warning_controls(self):
        for setting in ("ENABLE", "DISABLE"):
            src = (self.layers + "DRC INCREMENTAL CONNECT WARNING " + setting + "\n"
                   + "CONNECT Track\n" + self.reset + self.next_block + self.use)
            self.check(src, "semantic.connect.disconnect_inactive", "DISCONNECT", strict=False, severity="warning")
            self.check(src, "semantic.connect.disconnect_inactive", "DISCONNECT")
            self.check(src + self.enabled, self.lost, "Track")
        self.check("LAYOUT SYSTEM SPICE\n" + self.start + self.reset + self.next_block + self.use)

    def test_guarded_reset_and_reconnection(self):
        reset = "#IFDEF FLAG\nDISCONNECT\n#ENDIF\n"
        base = self.start + reset + self.next_block
        self.check(base + self.use, self.conditional, "Track", strict=False, severity="warning")
        self.check(base + self.use, self.conditional, "Track")
        self.check(base + "#IFDEF FLAG\nCONNECT Track\n#ENDIF\n" + self.use)
        self.check(base + "#IFNDEF FLAG\n" + self.use + "#ENDIF\n")
        self.check(base + "#IFDEF FLAG\n" + self.use + "#ENDIF\n", self.lost, "Track")
        self.check(self.start + reset + "#IFNDEF FLAG\n" + self.next_block + "#ENDIF\n" + self.use)

    def test_repeated_blocks_and_operand_identity(self):
        base = self.start + "DISCONNECT CONNECT Pad DISCONNECT CONNECT Track DISCONNECT\n"
        self.check(base + self.use)
        self.check(base + self.next_block + self.use, self.lost, "Track")
        self.check(base + self.next_block + self.use.replace("Track", "71"), self.lost, "71")
        self.check(base + self.next_block + self.use.replace("Track", '"tRaCk"'), self.lost, '"tRaCk"')
        self.check(base + self.next_block + "Probe { COPY Track }\n")
        self.check(base + self.next_block + self.use.replace("Track", "Stud"))

    def test_guarded_alias_can_restore_connectivity(self):
        base = (self.start + "#IFDEF PICK\nLAYER Route 71\n#ELSE\nLAYER Route 72\n#ENDIF\n"
                + self.reset + "CONNECT Route\n")
        self.check(base + self.use, self.conditional, "Track", strict=False, severity="warning")
        self.check(base + "#IFDEF PICK\n" + self.use + "#ENDIF\n")
        self.check(base + "#IFNDEF PICK\n" + self.use + "#ENDIF\n", self.lost, "Track")

    def test_rule_body_guard_and_assignment(self):
        base = self.start + "#IFDEF PICK\nDISCONNECT\n#ENDIF\n" + self.next_block
        rule = "Probe {\n#IFDEF PICK\nFiltered = NET AREA Track > 2\nCOPY Filtered\n#ELSE\nCOPY Pad\n#ENDIF\n}\n"
        self.check(base + rule, self.lost, "Track")
        self.check(base + rule.replace("#IFDEF", "#IFNDEF"))

    def test_equivalent_copies_but_not_the_source_restore_a_connection(self):
        base = (self.layers + self.enabled + "WireA = COPY Track\nWireB = COPY Track\n"
                + "CONNECT WireA\n" + self.reset)
        use = self.use.replace("Track", "WireA")
        self.check(base + "CONNECT Track\n" + use, self.lost, "WireA")
        self.check(base + "CONNECT WireB\n" + use)

    def test_attachment_and_unresolved_input(self):
        base = self.start + self.reset + self.next_block
        self.check(base + "ATTACH Stud Track\n")
        self.check(base + "INCLUDE unknown\n" + self.use, strict=False)
        self.check(base + "DMACRO Spare { CONNECT Track }\n" + self.use, self.lost, "Track")

    def test_guards_unrelated_to_lost_layer(self):
        other = "".join(f"#IFDEF ALT{i}\nCONNECT Stud\n#ENDIF\n" for i in range(12))
        self.check(self.start + self.reset + self.next_block + other + self.use, self.lost, "Track")

    def test_configuration_matrix(self):
        # Evaluate both values of a shared flag independently of the parser's guards.
        cases = []
        for choices in product((None, True, False), repeat=4):
            rows = ("CONNECT Track\n", self.reset, self.next_block, "CONNECT Track\n")
            src = self.layers + self.enabled
            for row, condition in zip(rows, choices):
                if condition is not None:
                    row = ("#IFDEF" if condition else "#IFNDEF") + " PICK\n" + row + "#ENDIF\n"
                src += row
            src += self.use
            outcomes = set()
            for flag in (True, False):
                prior, reset, restart, restored = (c is None or c == flag for c in choices)
                outcomes.add(prior and reset and restart and not restored)
            want = []
            if True in outcomes:
                pos = src.rindex("Track")
                code, severity = (self.lost, "error") if len(outcomes) == 1 else (self.conditional, "warning")
                want.append((code, severity, pos, pos + len("Track")))
            cases.append((src, want))
        check_matrix(self, cases)
