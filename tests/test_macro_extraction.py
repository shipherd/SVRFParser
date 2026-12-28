from itertools import product

from tests.parser_checks import CrossParserChecks, check_matrix


LAYERS = "LAYER MetalA 1\nLAYER MetalB 2\n"
RELAY = ("DMACRO Relay FromPin ToPin {\n"
         "  TmpWire = COPY FromPin\n"
         "  ToPin = COPY TmpWire\n"
         "}\n")
NESTED = (RELAY + "DMACRO Forward SrcPin DstPin {\n"
          "  CMACRO Relay SrcPin InternalPin\n"
          "  CMACRO Relay InternalPin DstPin\n"
          "}\n")
DEPENDENT = "semantic.connect.dependent_layer"
CONDITIONAL = "semantic.connect.conditional_dependent_layer"


class MacroExtractionTests(CrossParserChecks):
    def test_exported_attach_source_is_derived(self):
        src = LAYERS + RELAY + "CMACRO Relay MetalA DerivedWire\nCONNECT MetalB\n"
        self.check(src + "ATTACH DerivedWire MetalB", "semantic.attach.derived_source", "DerivedWire")
        self.check(src + "ATTACH MetalA MetalB")

    def test_direct_and_transitive_outputs(self):
        direct = RELAY.replace("COPY FromPin", "NET FromPin vdd")
        for definition, call in ((direct, "CMACRO Relay MetalA Exported"),
                                 (NESTED + "Bad = NET MetalA vdd\n", "CMACRO Forward Bad Exported"),
                                 ("#USING KEYWORD FMACRO\n" + direct, "FMACRO Relay(MetalA Exported)")):
            src = LAYERS + definition + call + "\n"
            self.check(src + "CONNECT Exported MetalB", DEPENDENT, "Exported")
            self.check(src + "CONNECT MetalA MetalB BY Exported", DEPENDENT, "Exported")
            self.check(src + "DRC INCREMENTAL CONNECT YES\nCONNECT Exported MetalB")

    def test_private_layers_and_rule_scope_do_not_escape(self):
        src = (LAYERS + NESTED + "TmpWire = NET MetalA vdd\n"
               "CMACRO Forward TmpWire WireA\nCMACRO Forward MetalB WireB\n"
               "R { CMACRO Forward TmpWire WireB\nCOPY WireB }\n")
        self.check(src + "CONNECT WireB")
        self.check(src + "CONNECT WireA", DEPENDENT, "WireA")

    def test_device_output_with_quoted_forward_reference(self):
        src = (LAYERS + NESTED + 'CMACRO Forward "Seed Wire" "Output Wire"\n'
               '"Seed Wire" = DEVICE LAYER M\nCONNECT "output wire" MetalB')
        self.check(src, "semantic.device_layer.extraction_input", '"output wire"')

    def test_scalar_parameter_is_not_a_layer_input(self):
        src = (LAYERS + "Bad = NET MetalA vdd\n"
               "DMACRO Resize Delta DstPin { DstPin = SIZE MetalB BY Delta }\n"
               "CMACRO Resize Bad Exported\nCONNECT Exported")
        self.check(src)

    def test_guarded_outputs_match_all_reachable_inputs(self):
        cases = []
        for first, second, use in product((False, True), (False, True), (None, False, True)):
            src = LAYERS + RELAY + "Bad = NET MetalA vdd\n#IFDEF Mode\n"
            for bad, end in ((first, "#ELSE"), (second, "#ENDIF")):
                src += f"CMACRO Relay {'Bad' if bad else 'MetalB'} Exported\n{end}\n"
            if use is not None:
                src += "#IFDEF Mode\n" if use else "#IFNDEF Mode\n"
            src += "CONNECT Exported"
            pos = src.rindex("Exported")
            if use is not None:
                src += "\n#ENDIF"
            possible = (first, second) if use is None else (first if use else second,)
            code = DEPENDENT if all(possible) else CONDITIONAL
            severity = "error" if all(possible) else "warning"
            cases.append((src, [(code, severity, pos, pos + 8)] if any(possible) else []))
        check_matrix(self, cases)

    def test_contact_priority_preserves_copy_depth_and_numbered_layers(self):
        base = ('LAYER U 1\nLAYER M 2\nLAYER L 3\nLAYER V 4\nLAYER "004" 5\nCONNECT U\n')
        contacts = "\nSCONNECT U M BY First\nSCONNECT M L BY Second"
        direct = "DMACRO LinkPin src dst { dst = COPY src }\n"
        cases = []
        for definition, first, second, same in (
            (direct, "LinkPin V First", "CMACRO LinkPin V Second", True),
            (direct, "LinkPin 004 First", "Second = COPY V", True),
            (direct, 'LinkPin "004" First', "Second = COPY V", False),
            (RELAY, "Relay V First", "Second = COPY COPY V", True),
            (RELAY, "Relay V First", "Second = COPY V", False),
            (RELAY, "Relay V First", 'CMACRO Relay "004" Second', False),
            (NESTED, "Forward 4 First", "Second = COPY COPY COPY COPY V", True),
            (NESTED, "Forward V First", "CMACRO Relay V Second", False),
        ):
            src = base + definition + "CMACRO " + first + "\n" + second + contacts
            issue = ("semantic.connect.contact_priority", "error", src.rindex("Second"), len(src))
            cases.append((src, [issue] if same else []))
        check_matrix(self, cases, strict=True)
