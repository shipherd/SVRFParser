from tests.parser_checks import CrossParserChecks


class ConnectLayerRoleTests(CrossParserChecks):
    def test_rule_group_is_not_a_layer_definition(self):
        group = "GROUP Bundle Probe\nProbe { COPY 1 }\n"
        self.check(group + "DRC SELECT CHECK Bundle")
        self.check(group + "GROUP Parent Bundle")
        for statement, code in (
            ("Y = COPY Bundle", "semantic.reference.undefined"),
            ("Y = Bundle AND 1", "semantic.reference.undefined"),
            ("LAYOUT WINDOW LAYER Bundle", "semantic.reference.undefined"),
            ("CONNECT Bundle 1", "semantic.connect.unknown_layer"),
            ("CONNECT 1 2 BY Bundle", "semantic.connect.unknown_via"),
            ("CONNECT 1\nSCONNECT 1 Bundle", "semantic.connect.unknown_layer"),
            ("CONNECT 1\nSCONNECT 1 2 BY Bundle", "semantic.connect.unknown_via"),
        ):
            with self.subTest(statement=statement):
                self.check(group + statement, code, "Bundle")

    def test_rule_group_cannot_hide_conditional_layer(self):
        for name in ("Bundle", "Tech::Bundle"):
            head = f"GROUP {name} Probe\nProbe {{ COPY 1 }}\n#IFDEF Enabled\nLAYER {name} 7\n#ENDIF\n"
            for use in (f"Y = COPY {name}", f"CONNECT 1 2 BY {name}"):
                with self.subTest(use=use):
                    self.check(head + use, "semantic.reference.conditional", name)
                    self.check(head + "#IFDEF Enabled\n" + use + "\n#ENDIF")
                    self.check(head + "#IFNDEF Enabled\n" + use + "\n#ENDIF",
                               "semantic.reference.unavailable_branch", name)

    def test_forward_layer_can_share_a_rule_group_name(self):
        src = ("GROUP Shared R\nR { COPY 1 }\n"
               "CONNECT 1 2 BY Shared\nSCONNECT 3 4\nLAYER Shared 3")
        self.trees(src)
        self.check(src)

    def test_qualified_layer_local_to_another_scope(self):
        for owner in ("R { Tech::Wire = COPY 1\n COPY 1 }",
                      "DMACRO Build X { Tech::Wire = COPY X }"):
            for use in ("Y = COPY ", "Y = 1 AND ", "LAYOUT WINDOW LAYER ", "CONNECT 1 "):
                with self.subTest(owner=owner, use=use):
                    source = owner + "\n" + use + "tech::Wire"
                    self.check(source, "semantic.reference.local_scope_only", "tech::Wire")
                    self.check(source + "\nLAYER Tech::Wire 6")
                    self.check(use + "tech::Wire")  # No declaration: may be external.

    def test_qualified_contact_supplies_only_its_own_upper(self):
        src = "LAYER P::Tap 4\nLAYER Q::Tap 5\nCONNECT 1 2 BY p::tap\n"
        self.check(src + "SCONNECT 4 3")
        self.check(src + "SCONNECT Q::Tap 3", "semantic.connect.upper_unconnected", "Q::Tap")

    def test_macro_call_defers_upper_connectivity_but_not_contact_lookup(self):
        definition = "DMACRO Build X { T = COPY X }\n"
        self.check(definition + "SCONNECT 1 2", "semantic.connect.upper_unconnected", "1")
        src = definition + "CMACRO Build 1\nSCONNECT 1 2"
        self.check(src)
        self.check(src + " BY Missing", "semantic.connect.unknown_via", "Missing")

    def test_external_link_name_does_not_declare_a_layer(self):
        src = "CONNECT 1\nSCONNECT 1 2 BY 3 LINK RemoteNet"
        self.check(src)
        self.check(src + "\nCONNECT RemoteNet", "semantic.connect.unknown_layer", "RemoteNet")
