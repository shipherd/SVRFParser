from itertools import product

from tests.parser_checks import CrossParserChecks, check_matrix


BUILD = "DMACRO Build SourcePin TargetPin { TargetPin = COPY SourcePin }\n"
STAGE = ("DMACRO Build SourcePin TargetPin {\n"
         "  tmpWire = COPY SourcePin\n  TargetPin = COPY tmpWire\n}\n")
CYCLE = "semantic.assignment.cycle"


class MacroLayerCycles(CrossParserChecks):
    def assert_cycles(self, src, *markers):
        expected = []
        for marker in markers:
            pos = src.index(marker)
            expected.append((CYCLE, "error", pos, pos + len(marker.split()[0])))
        self.check_diagnostics(src, expected)

    def test_input_site_not_output_or_private_intermediate(self):
        for definition in (BUILD, STAGE, BUILD.replace("COPY SourcePin", "SourcePin OR SourcePin")):
            self.assert_cycles(definition + 'CMACRO Build Wire "wire"', 'Wire "wire"')
            self.assert_cycles(definition + "CMACRO Build Wire Wire", "Wire Wire")

    def test_cross_invocation_cycle(self):
        for definition in (BUILD, STAGE):
            self.assert_cycles(definition + "CMACRO Build WireA WireB\nCMACRO Build WireB WireA",
                               "WireA WireB", "WireB WireA")
            self.check(definition + "LAYER WireA 1\nCMACRO Build WireA WireB\nCMACRO Build WireB WireC")

    def test_mixed_macro_and_ordinary_assignment_in_rule(self):
        src = STAGE + "R {\nCMACRO Build WireA WireB\nWireA = COPY WireB\nCOPY WireA\n}"
        self.assert_cycles(src, "WireA WireB", "WireB\nCOPY")

    def test_nested_forwarding_and_fmacro(self):
        src = STAGE + "DMACRO OuterPin dst src { CMACRO Build src dst }\n"
        self.assert_cycles(src + "CMACRO OuterPin wireA WireA", "WireA")
        self.assert_cycles("#USING KEYWORD FMACRO\n" + src + "FMACRO OuterPin(wireA WireA)", "WireA")

    def test_disjoint_call_paths_do_not_close_a_cycle(self):
        self.check(BUILD + "#IFDEF Mode\nCMACRO Build WireA WireB\nWireA = COPY 1\n"
                           "#ELSE\nCMACRO Build WireB WireA\nWireB = COPY 2\n#ENDIF")

    def test_call_cycle_requires_one_reachable_configuration(self):
        wrapper = BUILD + "DMACRO RelayStage FromX ToX { CMACRO Build FromX ToX }\n"
        cases = []
        for flags in product(("F", "!F", "G", "!G"), repeat=3):
            reachable = any(all(state[flag[-1]] == (len(flag) == 1) for flag in flags)
                            for state in (dict(F=f, G=g) for f, g in product((False, True), repeat=2)))
            for definition, macro in ((BUILD, "Build"), (STAGE, "Build"), (wrapper, "RelayStage")):
                src = definition
                sites = []
                for name, target, flag in zip("ABC", "BCA", flags):
                    keyword = "#IFNDEF" if flag.startswith("!") else "#IFDEF"
                    src += f"{keyword} {flag[-1]}\nCMACRO {macro} "
                    sites.append((CYCLE, "error", len(src), len(src) + 1))
                    src += f"{target} {name}\n#ELSE\n{name} = COPY 1\n#ENDIF\n"
                cases.append((src, sites if reachable else []))
        check_matrix(self, cases, strict=True)

    def test_export_is_derived_not_original(self):
        self.check(BUILD + "CMACRO Build 1 WireA\nLAYOUT WINDOW LAYER WireA",
                   "semantic.window_layer.original_layer", "WireA")

    def test_only_actual_input_operands_require_defined_layers(self):
        for definition in (BUILD, STAGE, BUILD.replace("COPY SourcePin", "SourcePin OR SourcePin")):
            for arg in ("MissingWire", '"Missing Wire"'):
                fragment = definition + f"CMACRO Build {arg} WireB"
                self.check(fragment)
                self.check("LAYER BaseWire 1\n" + fragment, "semantic.reference.undefined", arg)
                self.check(fragment + "\nProbe { COPY WireB }", "semantic.reference.undefined", arg)
            self.check(definition + "CMACRO Build WireA WireB\nLAYER WireA 2")
        self.check(BUILD + "R { WireA = COPY 1\nCMACRO Build WireA WireB\nCOPY WireB }")
        self.check(BUILD + "CMACRO Build Param WireB\nVARIABLE PARAM 3",
                   "semantic.variable.before_definition", "Param")

    def test_duplicate_definitions_are_local_to_one_rule(self):
        for first in ("CMACRO Build 1 Wire", "Wire = COPY 1"):
            self.check(BUILD + "R {\n" + first + "\nwire = COPY 2\nCOPY Wire\n}",
                       "semantic.duplicate_layer", "wire = COPY 2")
        self.check(BUILD + "R {\nCMACRO Build 1 Wire\nCMACRO Build 2 wire\nCOPY Wire\n}",
                   "semantic.duplicate_layer", "wire")
        self.check(BUILD + "Wire = COPY 2\nR { CMACRO Build 1 Wire\nCOPY Wire }\n"
                           "S { CMACRO Build 2 Wire\nCOPY Wire }")
        self.check("R {\n#IFDEF Mode\nWire = COPY 1\n#ELSE\nWire = COPY 2\n#ENDIF\nCOPY Wire\n}")
