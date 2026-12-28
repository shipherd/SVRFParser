"""DEVICE recognition, default values and scoped property programs."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


LAYERS = "LAYER Seed 1\nLAYER Wire 2\nLAYER Aux 3\nLAYER Notes 4\n"
DEVICE = LAYERS + "DEVICE MN(Model) Seed Seed(G) Wire(S) Wire(D)"
CAP = LAYERS + "DEV C(Plate) Seed Wire Seed"
PROGRAM = "[PROPERTY W, L\nW = PERIM_CO (Seed, Wire)\nL = AREA(Seed) / W\n]"
ANNOTATION = '[PROPERTY Gain\nGain = DFM_NUM_VAL(Notes, "gain")\n]'


class DeviceProgramTests(CrossParserChecks):
    def test_parameter_values_are_never_concatenated(self):
        for gap in (" ", "\n", "\r\n"):
            src = CAP + gap + "[6.760E-2" + gap + "0] LAYER Next 5"
            root, _ = self.trees(src)
            device, following = root.statements[4:]
            self.assertEqual(following.name, "NEXT")
            self.assertEqual(device.aux_layers, [])
            spec = device.property_specification
            self.assertIsInstance(spec, ast.DeviceParameters)
            self.assertEqual([n.value for n in spec.values], [0.0676, 0])
            self.assertEqual([n.source_text for n in spec.values], ["6.760E-2", "0"])
            self.check(src)

    def test_parameter_count_and_type(self):
        for element in ("R", "MN", "MP", "MD", "ME"):
            src = LAYERS + f"DEV {element}(Type) Seed Wire Seed [0.4 -2.5]"
            self.check(src, "semantic.device.parameter_count", "-2.5")
        self.check(CAP + " [2 3 +4]", "semantic.device.parameter_count", "+4")
        self.check(LAYERS + "DEV Custom Seed Wire [1.5]", "semantic.device.parameter_type", "[1.5]")
        self.check("VARIABLE Factor 3\n" + CAP + " [Factor -1]")
        self.check(CAP + " [Unknown]", "semantic.reference.scalar_undefined", "Unknown")

    def test_inline_and_multiline_programs_have_identical_ownership(self):
        first = None
        for gap in (" ", "\n", "\r\n"):
            src = gap.join((DEVICE, "<Aux>", PROGRAM, "<Notes>", "<Wire>", ANNOTATION, "After = COPY Seed"))
            root, _ = self.trees(src)
            device, following = root.statements[4:]
            self.assertEqual(following.name, "AFTER")
            self.assertEqual(device.aux_layers, ["AUX"])
            self.assertEqual([n.source_text for n in device.annotation_layers], ["<Notes>", "<Wire>"])
            self.assertEqual([n.source_text for n in device.programs], [PROGRAM, ANNOTATION])
            self.assertEqual(device.property_specification.properties, ["W", "L"])
            self.assertEqual(device.annotation_program.properties, ["GAIN"])
            self.assertEqual(device.source_text, src[src.index("DEVICE"):src.index(ANNOTATION)+len(ANNOTATION)])
            if first is not None:
                self.assertTrue(device.structurally_equal(first))
            first = device
            self.check(src)

    def test_direct_transfer_and_blank_annotation(self):
        self.trees("[PROPERTY]")
        for tail in ("", " []"):
            src = CAP + " [1.5 0.04] <Notes>" + tail
            tree, _ = self.trees(src)
            device = tree.statements[-1]
            self.assertEqual(device.annotation_layers[0].name, "NOTES")
            self.assertEqual(device.annotation_program is None, not tail)
            self.check(src)
        self.check(DEVICE + " " + PROGRAM + " <Absent>", "semantic.device.unknown_annotation_layer", "<Absent>")

    def test_debug_ranges_and_selection_order(self):
        src = (DEVICE + ' [DEBUG CELL="Top Cell" 0, 2-11\nDEBUG 12\nPROPERTY W\nW=1\n]'
               '\n<Notes> [DEBUG 1-5\nSELECT Seed, Wire\nSELECT Aux\nPROPERTY X\nX=2\n]')
        root, _ = self.trees(src)
        first, second = root.statements[-1].programs
        debug, extra = first.controls
        self.assertEqual(debug.cell.value, "Top Cell")
        self.assertEqual([(lo.value, hi.value if hi else None) for lo, hi in debug.ranges], [(0, None), (2, 11)])
        self.assertEqual(extra.source_text, "DEBUG 12")
        self.assertEqual([[n.name for n in item.layers] for item in second.controls[1:]], [["SEED", "WIRE"], ["AUX"]])
        self.check(src)
        self.check(src.replace("SELECT Aux", "SELECT Missing"), "semantic.device.unknown_selection_layer", "Missing")

    def test_unbraced_if_binds_to_nearest_else(self):
        src = (DEVICE + " [PROPERTY X\nIF ( X < 3 ) IF (X > 0) X=4 ELSE X=5\n"
               "ELSE IF (X == 8) X=7\nELSE X=9\n]")
        root, _ = self.trees(src)
        outer, = root.statements[-1].property_specification.body
        self.assertEqual(outer.condition.source_text, "X < 3")
        inner, = outer.then_body
        self.assertEqual(inner.then_body[0].expression.value, 4)
        self.assertEqual(inner.else_body[0].expression.value, 5)
        self.assertEqual(outer.elseifs[0][1][0].expression.value, 7)
        self.assertEqual(outer.else_body[0].expression.value, 9)
        self.check(src)

    def test_property_control_and_argument_delimiters(self):
        for stmt in ("IF X X=4", "X=PERIM_CO(Seed Wire)", "X=AREA(Seed,)",
                     "X=DFM_NUM_VAL(Seed)", "X=DFM_VEC_VAL(Seed, 1)", "X=DFM_STR_VAL(Seed, Key, S, D)"):
            with self.subTest(stmt=stmt):
                src = DEVICE + " [PROPERTY X\n" + stmt + "\n]"
                _, ds = parse_with_diagnostics(src)
                self.assertIn("parser.parse_error", [d.code for d in ds])
                if os.getenv("SVRF_NATIVE_EXE"):
                    d, = json.loads(self.native(src, "--strict", "--diagnostics", rc=1))
                    self.assertEqual(d["code"], "parser.parse_error")

    def test_device_inside_macro_uses_device_grammar(self):
        src = "DMACRO Extract S P {\nDEV R S P P [PROPERTY V\nV=PERIM (S)\n]\n}"
        root, _ = self.trees(src)
        device, = root.statements[0].body
        self.assertIsInstance(device, ast.Device)
        self.assertEqual(device.property_specification.body[0].expression.name, "PERIM")
        self.check(src)

    def test_property_declarations_are_local_and_conditional(self):
        src = DEVICE + " [PROP Width\nHIDDEN PROPERTY Temp\nPROPERTY More\nLocal = 1\nWidth = Temp + More + Local\n]"
        self.check(src)
        self.check(src + " <Notes> [PROPERTY Attr\nAttr = Temp + Width + More\n]")
        self.check(src + " <Notes> [PROPERTY Attr\nAttr = Local\n]", "semantic.reference.local_scope_only", "Local")
        guarded = DEVICE + " [PROPERTY Width\n#IFDEF ENABLE\nPROPERTY Extra\n#ENDIF\nWidth=Extra\n]"
        self.check(guarded, "semantic.reference.conditional", "Extra", strict=False, severity="warning")
        guarded = guarded.replace("Width=Extra", "Width=1") + " <Notes> [PROPERTY Other\nOther = Extra\n]"
        self.check(guarded, "semantic.reference.conditional", "Extra", strict=False, severity="warning")
        duplicate = "[PROPERTY Value, value\nValue=1\n]"
        self.check(DEVICE + " " + duplicate, "semantic.device.duplicate_property", duplicate)

    def test_annotation_property_keys_are_not_variable_references(self):
        base = LAYERS + "DEV C Seed Wire(PortA) Seed(PortB) [PROPERTY X\nX=AREA(PortA)] <Notes>"
        for kind in ("NUM", "NUMERIC", "VEC", "VECTOR", "STR", "STRING"):
            for suffix in ("VAL", "VALUE"):
                call = f"DFM_{kind}_{suffix}(Notes, Key, PortA)"
                self.check(base + f" [PROPERTY Y\nY={call}\n]")
        root, _ = self.trees(base + " [PROPERTY Y\nY = DFM_NUM_VAL(Notes, CaseKey, PortB)\n]")
        _, key, pin = root.statements[-1].annotation_program.body[0].expression.args
        self.assertIsInstance(key, ast.DfmPropertyLabel)
        self.assertEqual((key.name, key.source_text, pin.source_text), ("CaseKey", "CaseKey", "PortB"))
        self.check(base + " [PROPERTY Y\nY=DFM_NUM_VAL(Notes, Key, BadPin)\n]", "semantic.reference.undefined", "BadPin")
        self.check(base + " [PROPERTY Y\nY=OTHER(Notes, Key)\n]", "semantic.reference.undefined", "Key")
        self.check(base.replace("<Notes>", "<Absent>") + " [PROPERTY Y\nY=DFM_NUM_VAL(Absent, Key)\n]",
                   "semantic.device.unknown_annotation_layer", "<Absent>")

    def test_bad_parameters_and_controls_preserve_next_definition(self):
        for tail in ("[0.1", "[1 +]", "[]", "<Aux", "[PROPERTY]", "[PROPERTY X,]",
                     "[DEBUG 3-2\nPROPERTY X]", "[DEBUG 1-\nPROPERTY X]",
                     "[DEBUG CELL=Top 0,\nPROPERTY X]", "[SELECT Wire\nPROPERTY X]",
                     "[0.1] <Notes> [SELECT Wire\nDEBUG 1\nPROPERTY X]", "[0.1] <Notes> [0.5]"):
            with self.subTest(tail=tail):
                src = DEVICE + " " + tail + "\nAfter = COPY Seed"
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                self.assertEqual(tree.statements[-1].name, "AFTER")
                if os.getenv("SVRF_NATIVE_EXE"):
                    native = json.loads(self.native(src, "--ast"))
                    self.assertEqual(native["statements"][-1]["name"], "AFTER")
                    d, = json.loads(self.native(src, "--diagnostics"))
                    self.assertEqual((d["code"], d["start_offset"]), (ds[0].code, ds[0].start_offset))

    def test_program_must_close_before_macro_ends(self):
        src = "DMACRO Part {\nDEV R S A B [PROPERTY X\n#DECRYPT\nopaque\n#ENDCRYPT\n}\nLAYER Next 8"
        root, ds = parse_with_diagnostics(src)
        self.assertEqual([(d.code, d.start_offset) for d in ds], [("parser.property.unterminated", src.index("}"))])
        self.assertEqual(root.statements[-1].name, "NEXT")
        block = root.statements[0].body[0].property_specification
        self.assertEqual(block.body[0].parse_status, "opaque")
        if os.getenv("SVRF_NATIVE_EXE"):
            d, = json.loads(self.native(src, "--strict", "--diagnostics", rc=1))
            self.assertEqual((d["code"], d["start_offset"]), ("parser.property.unterminated", src.index("}")))
            self.assertEqual(json.loads(self.native(src, "--ast"))["statements"][-1]["name"], "NEXT")
