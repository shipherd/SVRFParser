from tests.parser_checks import CrossParserChecks


class ConnectNameTests(CrossParserChecks):
    def check_connections(self, source, expected):
        diagnostics = []
        for code, site in expected:
            pos = source.rindex(site)
            diagnostics.append(("semantic.connect." + code, "error", pos, pos + len(site)))
        self.check_diagnostics(source, diagnostics)

    def test_declared_name_does_not_supply_unrelated_upper(self):
        self.check_connections('LAYER "Bus?" 1\nCONNECT "BUS?"\nSCONNECT 2 3',
                   [("upper_unconnected", "2")])
        self.check_connections('LAYER "Bus?" 1\nCONNECT "BUS?"\nSCONNECT 1 3', [])

    def test_declared_contact_and_lower_are_the_same_layer(self):
        prefix = 'LAYER "Hole*" 3\nCONNECT 1\n'
        self.check_connections(prefix + 'SCONNECT 1 3 BY "hole*"', [("lower_role", '"hole*"')])
        self.check_connections(prefix + 'SCONNECT 1 "hole*" BY 3', [("lower_role", "3")])
        self.check_connections(prefix + 'SCONNECT 1 3 BY 4 LINK "hole*"', [])

    def test_hard_contact_supplies_only_its_own_upper(self):
        prefix = 'LAYER "Cut?" 3\nCONNECT 1 2 BY "cut?"\n'
        self.check_connections(prefix + 'SCONNECT 3 5', [])
        self.check_connections(prefix + 'SCONNECT 4 5', [("upper_unconnected", "4")])

    def test_layer_and_via_references_exclude_link(self):
        self.check_connections('CONNECT 1 Missing BY Absent Extra',
                   [("unknown_layer", "Missing"), ("unknown_layer", "Extra"), ("unknown_via", "Absent")])
        self.check_connections('CONNECT 1\nSCONNECT 1 Missing 2 BY Absent LINK External',
                   [("unknown_layer", "Missing"), ("unknown_via", "Absent")])
