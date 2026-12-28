"""Original layer set membership uses exact declaration names."""

from tests.parser_checks import CrossParserChecks


class LayerSetNameResolutionTests(CrossParserChecks):
    def test_qualified_forward_member_and_alias(self):
        src = ('LAYER Bundle Lib::"Pin?" 8\n'
               'LAYER Lib::"pin?" "Trace*"\n'
               'LAYER "TRACE*" 7\nCONNECT Bundle 7')
        self.trees(src)
        self.check(src, "semantic.connect.set_member", "7")

    def test_literal_set_name_at_extraction_sites(self):
        defs = 'LAYER "Wire*" 3 4\n'
        for use in ('CONNECT 3 "WIRE*"', 'CONNECT 3 5 BY "WIRE*"',
                    'CONNECT 3 5\nATTACH "WIRE*" 5', 'CONNECT 3\nLABEL ORDER "WIRE*"'):
            with self.subTest(use=use):
                self.check(defs + use, "semantic.connect.set_member", '"WIRE*"')

    def test_group_and_unresolved_patterns_are_not_layer_declarations(self):
        defs = 'GROUP "Net?" Probe\nProbe { COPY 6 }\nLAYER NetA 6 7\n'
        self.check(defs + 'LAYER Bundle "Net?" 8\nCONNECT Bundle 6',
                   "semantic.layer.member", '"Net?"')
        self.check(defs + 'CONNECT "Net*" 6')
        self.check(defs + 'LAYER Bundle "Net?" 8\nLAYER "Net?" 6 7\nCONNECT Bundle "Net?"',
                   "semantic.connect.set_overlap", '"Net?"')

    def test_destination_alias_to_forward_literal_set(self):
        src = ('LAYER Bundle "Pair?"\nLAYER "Pair?" 6 7\n'
               'LAYOUT RENAME TEXT BY LAYER 8 TO Bundle')
        self.check(src, "semantic.layout_edit.destination_set", "Bundle")

    def test_literal_destination_uses_exact_set_declaration(self):
        for target in ('"Pair?"', '"Bus*"'):
            with self.subTest(target=target):
                use = f"LAYOUT RENAME TEXT BY LAYER 8 TO {target}"
                single = f"LAYER {target} 6\n"
                multiple = f"LAYER {target} 6 7\n"
                self.check(multiple + use, "semantic.layout_edit.destination_set", target)
                self.check(single + use)
                self.check("LAYER PairA 6 7\nLAYER BusB 6 7\n" + use,
                           "semantic.layout_edit.unknown_layer", target)
                self.check("#IFDEF F\n" + multiple + "#ELSE\n" + single + "#ENDIF\n" + use,
                           "semantic.layout_edit.destination_set", target, strict=False, severity="warning")

    def test_branch_specific_set_and_single_layer(self):
        defs = '#IFDEF F\nLAYER "Bus?" 3 4\n#ELSE\nLAYER "Bus?" 5\n#ENDIF\n'
        self.check(defs + 'CONNECT 3 "bus?"', "semantic.connect.conditional_set_member",
                   '"bus?"', strict=False, severity="warning")
        self.check(defs + '#IFNDEF F\nCONNECT 3 "bus?"\n#ENDIF')
        self.check(defs + '#IFDEF F\nCONNECT 3 "bus?"\n#ENDIF',
                   "semantic.connect.set_member", '"bus?"')
